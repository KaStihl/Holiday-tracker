"""Promotions of the travel agencies for the tab "🏷️ Akcie" -> site/data/promos.json (run after side.py):

    python scraper/promos.py            # fetches at most once a day (Europe/Bratislava), otherwise keeps the cache
    DOVOLENKA_PROMOS_FORCE=1 python scraper/promos.py

Every agency has a small parser for its own promo pages (checked from GitHub runners on 2026-12-08, see AGENCIES):
server-rendered HTML or the JSON embedded in it, at most MAX_REQUESTS per agency and run (robots.txt is enforced by
common.get), and only once a day – promotions change slowly. An agency whose promo page can't be read legitimately
(terms forbid it, content loaded by JavaScript) is listed with a direct link only ("Pozrieť akcie na webe").
A promo is {name, kinds: ["fm"|"lm"|"kids"|"other"], max_pct, max_eur, deadline (YYYY-MM-DD), deadline_text,
conditions: [..], url (https), count (offers on the listing), page_max_pct (biggest discount on its first page),
from: "page"|"link"}. The page adds the statistics of our own offers (offers.json) itself, for the selected party.
Nothing here may fail the run: an agency that errors keeps its previous promos (marked stale) for up to STALE_DAYS.
"""

import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bs4 import BeautifulSoup  # noqa: E402

import common  # noqa: E402
from common import https_or_none, strip_accents  # noqa: E402

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Europe/Bratislava")
except Exception:  # pragma: no cover - zoneinfo/tzdata missing
    TZ = timezone(timedelta(hours=1))

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "site" / "data" / "promos.json"
VERSION = 1           # bump when AGENCIES/parsers change, so today's cache is not reused
MAX_REQUESTS = 5      # per agency and run (robots.txt not counted)
STALE_DAYS = 7        # an agency that fails keeps its previous promos this long
MAX_PROMOS = 8        # per agency
MAX_CONDITIONS = 6
SOON_DAYS = 14        # weekly digest: promos ending within this many days


def today_local(now=None):
    return (now or datetime.now(timezone.utc)).astimezone(TZ).date()


# --- text helpers ------------------------------------------------------------------------------------------------

def clean(s, limit=None):
    s = " ".join(str(s or "").replace("⁠", "").split())
    if limit and len(s) > limit:
        s = s[:limit - 1].rstrip(" ,;–-") + "…"
    return s


def fold(s):
    """lower case without accents (ß/ä kept readable: 'ermäßigung' -> 'ermaßigung')"""
    return strip_accents(str(s or "")).lower()


MONTHS = {  # accent-free prefixes, Slovak / Czech / German
    1: ("januar", "jan", "ledn", "janner", "jänner"), 2: ("februar", "feb", "unor", "unora"), 3: ("marec", "marca", "brez", "marz", "mar"),
    4: ("april", "dub"), 5: ("maj", "kvet", "mai"), 6: ("jun", "cerven"), 7: ("jul", "cervenec", "cervence"),
    8: ("august", "aug", "srp"), 9: ("septemb", "sept", "zari"), 10: ("oktob", "rij", "okt"), 11: ("novemb", "listopad", "nov"),
    12: ("decemb", "prosin", "dezemb", "dez"),
}
_NUM_DATE = r"(\d{1,2})\.\s?(\d{1,2})\.(?:\s?(\d{4}|\d{2})(?![\d.]))?"
_NAME_DATE = r"(\d{1,2})\.\s?([a-z]{3,10})(?:\s+(\d{4}))?"
_DL_RX = re.compile(r"\b(?:do|bis|until|till|az do|platnost do)\s+(?:dna\s+|zum\s+|einschließlich\s+)?(?:" + _NUM_DATE + "|" + _NAME_DATE + ")")
_SKIP_CTX = re.compile(r"nastup|odlet|termin|reisezeit|reisedatum|anreise|abflug|abreise|pobyt|splatn|doplat|druha zaloha|"
                       r"travel|cestovan|ubytovan|vek|rok(ov|y)?\b|jahr|jahre|alter")
_PREF_CTX = re.compile(r"kup|rezerv|buch|objedn|plati|len\b|nur\b|gultig|akci|aktion|angebot|predaj|zakup|najneskor|limit")


def _month(name):
    n = fold(name)
    for m, prefixes in MONTHS.items():
        if any(n.startswith(p) for p in prefixes):
            return m
    return None


def _mkdate(d, m, y, today):
    try:
        d, m = int(d), int(m)
        if y:
            y = int(y)
            y = y + 2000 if y < 100 else y
            return date(y, m, d)
        cand = date(today.year, m, d)
        # a day without a year: this year unless it lies more than 60 days back -> next year ("do 5.1." in December)
        return cand if cand >= today - timedelta(days=60) else date(today.year + 1, m, d)
    except (TypeError, ValueError):
        return None


def parse_deadline(text, today):
    """(date, matched text) of the promotion's deadline in Slovak / Czech / German text, or (None, None).
    'len do 15.12.', 'Rezervujte do 31. 3. 2027', 'zakúpené najneskôr do 31.12.2026', 'Buchbar bis 18.12.2026',
    'Frühbucher bis 31.01.27', 'platí do 31. ledna 2027', 'bis 31. Jänner 2027'. A 'do/bis' date right after travel
    words (nástup, odlet, termín, Reisezeitraum, splatná …) is a travel/payment date, not the deadline. A date after a
    booking word (kúpa, rezervujte, buchen, len, nur, platí …) wins over others; otherwise the first one in the text."""
    t = fold(text)
    best = None
    for m in _DL_RX.finditer(t):
        before = t[max(0, m.start() - 32):m.start()]
        if _SKIP_CTX.search(before):
            continue
        if m.group(1):
            d = _mkdate(m.group(1), m.group(2), m.group(3), today)
        else:
            mon = _month(m.group(5))
            d = _mkdate(m.group(4), mon, m.group(6), today) if mon else None
        if not d:
            continue
        pref = bool(_PREF_CTX.search(t[max(0, m.start() - 45):m.start() + 3]))
        if best is None or (pref and not best[2]):
            best = (d, clean(text_slice(text, m.start(), m.end())), pref)
            if pref:
                break
    return (best[0], best[1]) if best else (None, None)


def text_slice(text, a, b):
    """the original (accented) text of fold(text)[a:b] – fold() keeps the length for Latin text"""
    return str(text)[a:b] if len(fold(text)) == len(str(text)) else fold(text)[a:b]


_PCT_RX = re.compile(r"(\d{1,2})(?:[,.]\d)?\s?%")
_PCT_OK = re.compile(r"zlav|zlava|rabatt|sleva|slev|discount|usetr|spar|ermaß|ermass|minute|fruhbuch|fruehbuch|saving|lacnejs|nizsi")
_PCT_BAD = re.compile(r"kund|zufried|bewert|hodnot|recommend|odporuc|spokojn|uhrad|platb|zaloh|anzahl|\bvek\b")
_EUR_RX = re.compile(r"(?:€\s?(\d{2,4})(?:[,.]-*)?|(\d{2,4})(?:,-|,00)?\s?(?:€|eur\b))")
_EUR_OK = re.compile(r"zlav|rabatt|slev|bonus|usetr|spar|discount|nachlass|gutschrift")
_EUR_BAD = re.compile(r"\bod\b|\bab\b|cena|preis|pro person|p\.\s?p|hodnot|zaloh|anzahl|\bza\b")
_FM_RX = re.compile(r"first\s*-?\s*minute|first moment|fr[uü]h\s*-?\s*bucher|fruehbuch|early\s*-?\s*book")
_LM_RX = re.compile(r"last\s*-?\s*minute|lastminute|ultra last|kurzfristig")
_KIDS_RX = re.compile(r"(?:\bdeti\b|dieta|dietat|deto|\bdite\b|\bkind\w*|child\w*)[^!|]{0,45}?(?:zdarma|zadarmo|gratis|za\s?1\s?(?:€|eur)|free\b)"
                      r"|(?:zdarma|zadarmo|gratis)[^.!|]{0,15}(?:deti|dieta|kind)|kinderermaß|kinderermass|100\s?%\s?kinder|\d[\d ]*\s?deti za 1")
_COND_RX = re.compile(r"zaloh|anzahl|storn|zmena|umbuch|garanc|garanti|zdarma|zadarmo|gratis|flex|deti|kind|tiefpreis|"
                      r"najnizs|nizsia cena|fixn|bez poplat|kostenlos")


def kinds_of(text):
    t = fold(text)
    k = [name for name, rx in (("fm", _FM_RX), ("lm", _LM_RX), ("kids", _KIDS_RX)) if rx.search(t)]
    return k or ["other"]


def max_pct(text):
    t, best = fold(text), None
    for m in _PCT_RX.finditer(t):
        v = int(m.group(1))
        ctx = t[max(0, m.start() - 45):m.end() + 25]
        if not (5 <= v <= 90) or not _PCT_OK.search(ctx) or _PCT_BAD.search(ctx):
            continue
        best = max(best or 0, v)
    return best


def max_eur(text):
    t, best = fold(text), None
    for m in _EUR_RX.finditer(t):
        v = int(m.group(1) or m.group(2))
        before, ctx = t[max(0, m.start() - 14):m.start()], t[max(0, m.start() - 30):m.end() + 25]
        if v < 10 or not _EUR_OK.search(ctx) or _EUR_BAD.search(before):
            continue
        best = max(best or 0, v)
    return best


def conditions_of(lines, limit=MAX_CONDITIONS):
    out = []
    for line in lines:
        c = clean(line, 170)
        if len(c) >= 8 and _COND_RX.search(fold(c)) and c not in out:
            out.append(c)
        if len(out) >= limit:
            break
    return out


CTA_RX = re.compile(r"(?:\s*·?\s*(?:Jetzt (?:sparen|entdecken|Rabatt sichern)|Mehr (?:Infos?|erfahren)|Angebot entdecken|"
                    r"Zobraziť (?:viac|ponuky)|Rezervujte teraz|viac))+$", re.I)


def make_promo(name, text, url, today, conditions=None, kinds=None, src="page", **extra):
    """Promo dict from its name, its own text (name + description + badges) and link."""
    text = CTA_RX.sub("", clean(text)).strip(" ·")
    if name and fold(text).startswith(fold(clean(name))):  # teasers repeat their heading
        text = text[len(clean(name)):].lstrip(" ·:–-")
    full = f"{name} · {text}"
    dl, dl_text = parse_deadline(full, today)
    k = kinds_of(full)
    for x in kinds or []:
        if x not in k:
            k.append(x)
    if len(k) > 1 and "other" in k:
        k.remove("other")
    p = {"name": clean(name, 120), "kinds": k, "max_pct": max_pct(full), "max_eur": max_eur(full),
         "deadline": dl.isoformat() if dl else None, "deadline_text": dl_text, "text": clean(text, 220) or None,
         "conditions": conditions or [], "url": https_or_none(url), "from": src}
    p.update({k2: v for k2, v in extra.items() if v is not None})
    return p


def is_promo(p, badge=""):
    return bool(p["kinds"] != ["other"] or p["max_pct"] or p["max_eur"] or p["deadline"] or "akci" in fold(badge)
                or re.search(r"zlav|zliav|rabatt|sleva|aktion|bonus|gewinn", fold(p["name"] + " " + (p.get("text") or ""))))


def soup_of(html):
    return BeautifulSoup(html, "lxml")


def lines_of(el):
    return [clean(x) for x in el.get_text("\n").split("\n") if clean(x)]


def link_promo(name, url, kinds, note=None):
    return {"name": name, "kinds": kinds, "max_pct": None, "max_eur": None, "deadline": None, "deadline_text": None,
            "text": note, "conditions": [], "url": https_or_none(url), "from": "link"}


# --- agencies ------------------------------------------------------------------------------------------------------
# Each parser gets fetch(url) -> html (counted, robots-checked) and today; returns a list of promos.

SATUR = "https://www.satur.sk"


def satur_tiles(html, today):
    """Homepage 'Nenechajte si ujsť' tiles (images under /recommendation/): title, text, badge ('len do 15.12.')."""
    s = soup_of(html)
    out, seen = [], set()
    for img in s.select('img[src*="/recommendation/"]'):
        tile = img.find_parent("a", href=True) or img.find_parent("article")
        if tile is None or id(tile) in seen:
            continue
        seen.add(id(tile))
        h = tile.find(["h3", "h2"])
        if not h:
            continue
        a = tile if tile.name == "a" else (h.find("a", href=True) or tile.find("a", href=True))
        badge = " · ".join(clean(b.get_text()) for b in tile.select(".badge"))
        desc = " · ".join(clean(p.get_text()) for p in tile.find_all("p"))
        p = make_promo(clean(h.get_text()), " · ".join(x for x in (desc, badge) if x),
                       urljoin(SATUR + "/", a["href"]) if a else None, today)
        if is_promo(p, badge):
            out.append(p)
    return out


def card_stats(cards):
    """(max discount % on the page, number of cards) from satur.parse_cards() rows"""
    pcts = [round((1 - c["price_person"] / c["price_person_original"]) * 100) for c in cards
            if c.get("price_person") and c.get("price_person_original") and c["price_person_original"] > c["price_person"]]
    return (max(pcts) if pcts else None), len(cards)


def kids_cards(html):
    s = soup_of(html)
    return sum(1 for art in s.select("article") if _KIDS_RX.search(fold(art.get_text(" "))))


def satur(fetch, today):
    from adapters import satur as sat
    promos = satur_tiles(fetch(SATUR + "/"), today)
    fm_html = fetch(SATUR + "/first-minute")
    s = soup_of(fm_html)
    block = None
    for node in s.find_all(string=re.compile(r"V rámci obdobia|ďalej len", re.I)):
        block = node.find_parent(["div", "section"])
        break
    conds, dl = [], None
    if block is not None:
        txt = " ".join(lines_of(block))
        dl, _ = parse_deadline(txt, today)
        conds = conditions_of([li.get_text(" ") for li in block.find_all("li")] or re.split(r"[,;]\s+|\n", block.get_text("\n")))
    pct, n = card_stats(sat.parse_cards(fm_html))
    kids = kids_cards(fm_html)
    fm_url = SATUR + "/first-minute"
    tile = next((p for p in promos if p["url"] and urlsplit(p["url"]).path.rstrip("/") == "/first-minute"), None)
    if tile and (dl is None or dl < today):
        tile["kinds"] = sorted(set(tile["kinds"] + ["fm"]) - {"other"}, key=["fm", "lm", "kids", "other"].index)
        tile["conditions"] = (tile["conditions"] + conds)[:MAX_CONDITIONS]
        tile["page_max_pct"], tile["kids_offers"] = pct, kids or None
    else:
        h1 = s.find("h1")
        title = clean(s.title.get_text()) if s.title else ""
        season = re.search(r"20\d\d", title)
        name = "First minute" + (f" {season[0]}" if season else "") if h1 is None or len(clean(h1.get_text())) < 4 \
            else clean(h1.get_text()) + (f" {season[0]}" if season and season[0] not in h1.get_text() else "")
        promos.insert(0, make_promo(name, " ".join(conds), fm_url, today, conds, ["fm"], page_max_pct=pct,
                                    kids_offers=kids or None))
        if dl and dl >= today:
            promos[0]["deadline"] = dl.isoformat()
    lm_html = fetch(SATUR + "/last-minute")
    pct, n = card_stats(sat.parse_cards(lm_html))
    h1 = soup_of(lm_html).find("h1")
    promos.append(make_promo(clean(h1.get_text()) if h1 else "Last minute", "", SATUR + "/last-minute", today, [],
                             ["lm"], page_max_pct=pct, kids_offers=kids_cards(lm_html) or None))
    return promos


CEDOK = "https://www.cedok.sk"


def listing_promo(html, url, kind, today, name=None, currency_note=None):
    """FM / LM listing of the Čedok/Itaka Next.js platform: rates in __NEXT_DATA__ (promotions, catalogue price)."""
    from adapters import cedok as ced
    rates, total, _ = ced.parse_page(html)
    titles = []
    for r in rates:
        for pr in r.get("promotions") or []:
            t = clean(pr.get("title"))
            if t and t not in titles:
                titles.append(t)
    pcts = [round((1 - r["price"] / r["baseCatalogPrice"]) * 100) for r in rates
            if r.get("price") and (r.get("baseCatalogPrice") or 0) > r["price"]]
    s = soup_of(html)
    kids_txt = next((clean(x) for x in s.find_all(string=_kids_string) if len(clean(x)) < 80), None)
    base = "Last Minute" if kind == "lm" else "First Minute"
    nm = name or " – ".join([base] + [t for t in titles if fold(t) != fold(base)][:1])
    text = " · ".join(x for x in (kids_txt, currency_note) if x)
    return make_promo(nm, text, url, today, [kids_txt] if kids_txt else [], [kind],
                      count=total or None, page_max_pct=max(pcts) if pcts else None)


def _kids_string(s):
    return bool(s and _KIDS_RX.search(fold(s)))


def generic_page(html, url, today, kinds=None):
    """A campaign landing page: its h1 (or <title>) and the text right below the h1."""
    s = soup_of(html)
    for x in s(["script", "style", "noscript", "header", "footer", "nav", "svg"]):
        x.decompose()
    h1 = s.find("h1")
    name = clean(h1.get_text()) if h1 else clean(re.split(r"\s[|•–-]\s", s.title.get_text())[0]) if s.title else ""
    lines = lines_of(s.find("main") or s.body or s)
    if name in lines:
        lines = lines[lines.index(name) + 1:]
    lines = lines[:40]
    # sentences are split over inline tags (<strong>…): glue short pieces back together
    text = re.sub(r"\s+([,.!?])", r"\1", " ".join(lines[:14]))
    sentences = [x for x in re.split(r"(?<=[.!?])\s+", text) if x]
    return make_promo(name or "Akcia", text, url, today, conditions_of(sentences), kinds)


CAMPAIGN_RX = re.compile(r"zlav|akci|first|last|zdarma|bonus|slev|vypredaj|black|promo|deti")


def cedok(fetch, today):
    promos = [listing_promo(fetch(CEDOK + "/first-minute/"), CEDOK + "/first-minute/", "fm", today),
              listing_promo(fetch(CEDOK + "/last-minute/"), CEDOK + "/last-minute/", "lm", today)]
    s = soup_of(fetch(CEDOK + "/"))
    camp = []
    for a in s.find_all("a", href=True):
        u = urljoin(CEDOK + "/", a["href"])
        q = parse_qs(urlsplit(u).query)
        path = urlsplit(u).path
        if urlsplit(u).netloc == "www.cedok.sk" and "homepage_carousel" in q.get("utm_medium", []) \
                and CAMPAIGN_RX.search(path) and not path.startswith(("/vysledky-vyhladavania", "/first-minute", "/last-minute")):
            clean_u = CEDOK + path
            if clean_u not in camp:
                camp.append(clean_u)
    for u in camp[:1]:
        p = generic_page(fetch(u), u, today)
        if is_promo(p):
            promos.append(p)
    return promos


def dertour(home):
    def parse(fetch, today):
        html = fetch(home + "/first-minute")
        s = soup_of(html)
        for x in s.find_all("script", type="application/ld+json"):
            x.decompose()
        h1 = s.find("h1")
        benefits = [clean(b.get_text(" ")) for b in s.select(".f_benefit-text")]
        page = s.get_text("\n")
        faq = [clean(x) for x in page.split("\n") if re.search(r"zdarma až|najneskôr do|záloh\w* vo výške|bez storno", x)]
        dl, dl_text = parse_deadline(page, today)
        p = make_promo(clean(h1.get_text()) if h1 else "First minute", " · ".join(benefits), home + "/first-minute", today,
                       conditions_of(benefits + faq), ["fm"])
        if dl:
            p["deadline"], p["deadline_text"] = dl.isoformat(), dl_text
        return [p, link_promo("Last minute – najbližšie odlety", home + "/last-minute", ["lm"],
                              "Ponuka sa načítava až v prehliadači – pozrite priamo na webe.")]
    return parse


RUEFA = "https://www.ruefa.at"


def ruefa(fetch, today):
    url = RUEFA + "/urlaub/fruehbucher"
    s = soup_of(fetch(url))
    h1 = s.find("h1")
    items = [clean(li.get_text(" ")) for li in s.select(".teaser-block__segment li")]
    fam = next((clean(x.parent.get_text(" ")) for x in s.find_all(string=re.compile("Familienwochen"))), None)
    lines = items + ([fam] if fam else [])
    p = make_promo(clean(h1.get_text()) if h1 else "Frühbucher", " · ".join(i for i in items if re.search(r"rabatt|flex|aktion", i, re.I)),
                   url, today, conditions_of(lines + [i for i in items if "Rabatt" in i]), ["fm"])
    return [p, link_promo("Last-Minute-Urlaub", RUEFA + "/urlaub/lastminute", ["lm"],
                          "Ruefa predáva zájazdy mnohých cestoviek – zľavy sa líšia podľa organizátora.")]


BILLA = "https://www.billareisen.at"


def billa(fetch, today):
    s = soup_of(fetch(BILLA + "/Specials.html"))
    promos = []
    for h in s.select("h3.ITS_MOD_teaser--threesome__headline, h2.ITS_MOD_teaser--threesome__headline"):
        box = h.find_parent("a", href=True)
        cont = box or h.find_parent(class_=re.compile("teaser")) or h.parent
        # the teaser text box sits next to its image/link; climb until the box has a link
        up = cont
        for _ in range(3):
            if up.find("a", href=True) or up.name == "a":
                break
            up = up.parent
        a = up if up.name == "a" else up.find("a", href=True)
        callout = " · ".join(clean(c.get_text()) for c in up.select(".ITS_OBJ_txt-callout__text"))
        body = clean(cont.get_text(" ")).replace(clean(h.get_text(" ")), "", 1).strip()
        if callout and body.startswith(callout):
            body = body[len(callout):].strip()
        text = " · ".join(x for x in (callout, body) if x)
        p = make_promo(clean(h.get_text(" ")), text, urljoin(BILLA + "/", a["href"]) if a else BILLA + "/Specials.html", today)
        if is_promo(p) and not re.search(r"gutschein|inspiration|top wahl", fold(p["name"])):
            promos.append(p)
    html = fetch(BILLA + "/Specials/Fruehbucher.html")
    f = soup_of(html)
    h1 = f.find("h1")
    stage = f.select_one(".ITS_MOD_stage__teaser")
    text = clean(stage.get_text(" ")) if stage else ""
    promos.insert(0, make_promo(clean(h1.get_text()) if h1 else "Frühbucher", text, BILLA + "/Specials/Fruehbucher.html",
                                today, [], ["fm"]))
    return promos


ITAKA = "https://www.itaka.cz"


def itaka(fetch, today):
    url = ITAKA + "/last-minute/"
    return [listing_promo(fetch(url), url, "lm", today, name="Last minute",
                          currency_note="ceny v CZK, odlety z Prahy a Poľska")]


def _link_only(*promos):
    def parse(fetch, today):
        return [dict(p) for p in promos]
    return parse


JS_NOTE = "Stránka akcií sa načítava až v prehliadači (JavaScript) – údaje nevieme prečítať, pozrite priamo na webe."

AGENCIES = [
    # id, name, home, parser, link-only reason (None = scraped)
    ("satur", "Satur.sk", SATUR, satur, None),
    ("cedok", "Čedok", CEDOK, cedok, None),
    ("kartago", "Kartago Tours", "https://www.kartago.sk", dertour("https://www.kartago.sk"), None),
    ("fischer", "Fischer", "https://www.fischer.sk", dertour("https://www.fischer.sk"), None),
    ("billa_reisen", "BILLA Reisen", BILLA, billa, None),
    ("ruefa", "Ruefa", RUEFA, ruefa, None),
    ("itaka", "Itaka", ITAKA, itaka, None),
    ("hydrotour", "Hydrotour", "https://www.hydrotour.sk", _link_only(
        link_promo("Akcie a zľavy Hydrotour", "https://www.hydrotour.sk/", ["other"], JS_NOTE)),
     "web sa načítava JavaScriptom (stránky akcií bez obsahu pre server)"),
    ("tiptravel", "TIP travel", "https://tiptravel.sk", _link_only(
        link_promo("First Minute zľavy a akcie", "https://tiptravel.sk/info/zlavy/", ["fm"], JS_NOTE)),
     "zoznam akcií sa načítava JavaScriptom"),
    ("koala", "Koala Tours", "https://koala.sk", _link_only(
        link_promo("First Minute zľavy a akcie", "https://koala.sk/info/zlavy/", ["fm"], JS_NOTE)),
     "zoznam akcií sa načítava JavaScriptom"),
    ("invia", "Invia.sk", "https://www.invia.sk", _link_only(
        link_promo("Akcie a zľavy na Invia.sk", "https://www.invia.sk/", ["other"],
                   "Invia si vyhradzuje vyťažovanie textov a dát – len odkaz.")),
     "invia.sk zakazuje vyťažovanie textov a dát (TDM výhrada)"),
    ("tui_at", "TUI.at", "https://www.tui.at", _link_only(
        link_promo("Angebote & Frühbucher bei TUI", "https://www.tui.at/", ["other"],
                   "Podmienky TUI zakazujú automatický zber aj hlboké odkazy – len odkaz na úvodnú stránku.")),
     "podmienky TUI zakazujú automatický zber"),
    ("eximtours", "Exim Tours", "https://www.eximtours.sk", _link_only(
        link_promo("Exim Tours je súčasť Kartago Tours – first minute", "https://www.kartago.sk/first-minute", ["fm"],
                   "eximtours.sk presmerúva na kartago.sk – akcie Kartago Tours platia aj pre Exim.")),
     "eximtours.sk presmerúva na kartago.sk"),
]


def _now_iso(now):
    return now.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def fetch_agency(aid, name, home, parser, reason, get, today):
    count = {"n": 0}

    def fetch(url):
        if count["n"] >= MAX_REQUESTS:
            raise RuntimeError(f"more than {MAX_REQUESTS} requests for {aid}")
        count["n"] += 1
        return get(url)

    row = {"id": aid, "name": name, "home": home, "status": "link" if reason else "ok", "note": reason, "error": None}
    try:
        promos = parser(fetch, today)
        if not reason and not promos:
            row["status"] = "empty"
    except Exception as e:  # one agency never breaks the others or the run
        row["status"], row["error"], promos = "error", f"{type(e).__name__}: {str(e)[:160]}", []
    row["requests"] = count["n"]
    row["promos"] = finalize(promos, today)
    return row


def finalize(promos, today):
    """drop expired / nameless promos and duplicates, https-only links, at most MAX_PROMOS (FM/LM/kids first)"""
    out, seen = [], set()
    for p in promos:
        if not p.get("name") or (p.get("deadline") and p["deadline"] < today.isoformat()):
            continue
        key = fold(p["name"])
        if key in seen:
            continue
        seen.add(key)
        p["url"] = https_or_none(p.get("url"))
        out.append(p)
    rank = {"fm": 0, "lm": 1, "kids": 2, "other": 3}
    out.sort(key=lambda p: (p.get("from") == "link", min(rank.get(k, 3) for k in p["kinds"]),
                            -(p.get("max_pct") or p.get("page_max_pct") or 0)))
    return out[:MAX_PROMOS]


def load(path=None):
    try:
        return json.loads(Path(path or OUT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def build(get=None, now=None, prev=None, force=False, agencies=None):
    """promos.json dict. Reuses prev (today's cache) unless force; get(url) -> html is common.get by default."""
    now = now or datetime.now(timezone.utc)
    today = today_local(now)
    if prev and not force and prev.get("v") == VERSION and prev.get("day") == today.isoformat():
        print(f"[promos] cache from {prev.get('fetched_at')} (fetched today) – no requests")
        return prev, False
    get = get or (lambda u: common.get(u, retries=1, delay=1.5))
    old = {a["id"]: a for a in (prev or {}).get("agencies", [])}
    rows = []
    for aid, name, home, parser, reason in agencies or AGENCIES:
        row = fetch_agency(aid, name, home, parser, reason, get, today)
        o = old.get(aid)
        if row["status"] in ("error", "empty") and o and o.get("promos") and o.get("day") and \
                (today - date.fromisoformat(o["day"])).days <= STALE_DAYS:
            row["promos"], row["stale_since"] = finalize(o["promos"], today), o.get("day")
            row["day"] = o["day"]
        else:
            row["day"] = today.isoformat()
        rows.append(row)
        print(f"[promos] {aid}: {row['status']} {len(row['promos'])} promos, {row['requests']} requests"
              + (f" – {row['error']}" if row["error"] else ""))
    return {"v": VERSION, "fetched_at": _now_iso(now), "day": today.isoformat(), "agencies": rows}, True


def ending_soon(doc, today, days=SOON_DAYS):
    """[(agency name, promo)] with a deadline within `days` days (today included), soonest first"""
    out = []
    for a in (doc or {}).get("agencies", []):
        for p in a.get("promos", []):
            d = p.get("deadline")
            if d and today.isoformat() <= d <= (today + timedelta(days=days)).isoformat():
                out.append((a["name"], p))
    return sorted(out, key=lambda x: x[1]["deadline"])


def main():
    prev = load()
    try:
        doc, fetched = build(prev=prev, force=os.environ.get("DOVOLENKA_PROMOS_FORCE") == "1")
    except Exception as e:  # never fail the run
        print(f"[promos] failed: {type(e).__name__}: {e}")
        return
    if fetched:
        OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    n = sum(len(a["promos"]) for a in doc["agencies"])
    print(f"[promos] {n} promos from {len(doc['agencies'])} agencies -> {OUT.name}")


if __name__ == "__main__":
    main()
