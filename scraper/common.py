"""Shared helpers for adapters: polite HTTP, normalisation, offer construction."""

import hashlib
import os
import re
import threading
import time
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

import requests

UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0 Safari/537.36 dovolenka-tracker/1.0 (+https://github.com/KaStihl/Holiday-tracker)"
)

_local = threading.local()  # run.py scrapes the agencies in parallel threads (each agency itself sequentially)
_robots = {}


def session():
    s = getattr(_local, "session", None)
    if s is None:
        s = _local.session = requests.Session()
        s.headers.update({
            "User-Agent": UA,
            "Accept-Language": "sk-SK,sk;q=0.9,cs;q=0.8,en;q=0.7",
        })
    return s


DUMP_DIR = Path(__file__).resolve().parent / "debug"
_dump_n = 0


def dump(url, status, body):
    """DOVOLENKA_DUMP=1: keep every response body (max 1.5 MB) in debug/ for offline parser work."""
    global _dump_n
    if os.environ.get("DOVOLENKA_DUMP") != "1":
        return
    if not _dump_n and (DUMP_DIR / "index.txt").exists():  # continue numbering across processes
        _dump_n = len((DUMP_DIR / "index.txt").read_text().splitlines())
    _dump_n += 1
    parts = urlsplit(url)
    slug = re.sub(r"[^a-z0-9]+", "-", (parts.path + "-" + parts.query).lower()).strip("-")[:60] or "root"
    ext = "json" if body.lstrip()[:1] in ("{", "[") else "html"
    name = f"{_dump_n:03d}_{parts.netloc.replace('www.', '')}_{slug}.{ext}"
    DUMP_DIR.mkdir(exist_ok=True)
    (DUMP_DIR / name).write_text(body[:1_500_000], encoding="utf-8")
    with open(DUMP_DIR / "index.txt", "a", encoding="utf-8") as f:
        f.write(f"{_dump_n:03d} {status} {url}\n")


class RobotsDisallowed(Exception):
    pass


class Robots:
    """robots.txt with Google-style matching: '*' wildcards, '$' anchor, longest rule wins, Allow wins ties.
    (urllib.robotparser ignores wildcards and on Python 3.12 even let /direct/tour_hotel/ through.)"""

    def __init__(self, text, agent):
        agent = agent.lower()
        groups, cur, in_rules = [], None, False
        for line in text.splitlines():
            line = line.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            k, v = (x.strip() for x in line.split(":", 1))
            k = k.lower()
            if k == "user-agent":
                if cur is None or in_rules:
                    cur, in_rules = {"agents": [], "rules": []}, False
                    groups.append(cur)
                cur["agents"].append(v.lower())
            elif k in ("allow", "disallow") and cur is not None:
                in_rules = True
                if v:
                    cur["rules"].append((k == "allow", v))
        mine = [g for g in groups if any(a != "*" and a in agent for a in g["agents"])]
        mine = mine or [g for g in groups if "*" in g["agents"]]
        self.rules = [r for g in mine for r in g["rules"]]

    @staticmethod
    def _rx(pattern):
        rx = re.escape(pattern).replace(r"\*", ".*")
        return re.compile(rx[:-2] + "$" if rx.endswith(r"\$") else rx)

    def can_fetch(self, url):
        parts = urlsplit(url)
        path = (parts.path or "/") + ("?" + parts.query if parts.query else "")
        best = None
        for allow, pat in self.rules:
            if self._rx(pat).match(path) and (best is None or len(pat) > len(best[1])
                                              or (len(pat) == len(best[1]) and allow)):
                best = (allow, pat)
        return best is None or best[0]


def allowed(url):
    """robots.txt check, cached per host. Unreachable robots.txt counts as allowed."""
    parts = urlsplit(url)
    base = f"{parts.scheme}://{parts.netloc}"
    rp = _robots.get(base)
    if rp is None:
        try:
            r = session().get(base + "/robots.txt", timeout=15)
            dump(r.url, r.status_code, r.text)
            rp = Robots(r.text if r.ok else "", UA)
        except requests.RequestException:
            rp = Robots("", UA)
        _robots[base] = rp
    return rp.can_fetch(url)


def get(url, *, params=None, headers=None, retries=2, delay=1.5, as_json=False, method="GET", json_body=None,
        data=None, timeout=30):
    """GET/POST with robots check, small retry loop and a pause between calls."""
    if not allowed(url):
        raise RobotsDisallowed(url)
    last = None
    for attempt in range(retries + 1):
        try:
            r = session().request(method, url, params=params, headers=headers, json=json_body, data=data,
                                  timeout=timeout)
            dump(r.url if method == "GET" else url, r.status_code, r.text)
            if 400 <= r.status_code < 500 and r.status_code != 429:
                time.sleep(delay)
                r.raise_for_status()  # client errors (403 block, 404) are final, no retry
            if r.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(delay * (attempt + 2))
                continue
            r.raise_for_status()
            time.sleep(delay)
            return r.json() if as_json else r.text
        except requests.HTTPError as e:
            if e.response is not None and 400 <= e.response.status_code < 500 and e.response.status_code != 429:
                raise
            last = e
        except requests.RequestException as e:
            last = e
            if attempt < retries:
                time.sleep(delay * (attempt + 2))
    raise last


# --- normalisation ---------------------------------------------------------

def strip_accents(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


_BOARD_PATTERNS = [
    ("UAI", r"ultra\s*all|uai|ultra\s*all\s*inclusive|ultra\s*a\.?i"),
    ("AI", r"all\s*inclusive|\bai\b|all\s*incl|vsetko\s*v\s*cene|all-inclusive"),
    ("FB", r"plna\s*penzia|\bfb\b|full\s*board"),
    ("HB", r"polpenzia|\bhb\b|half\s*board|polopenze"),
    ("BB", r"ranajky|\bbb\b|snidane|breakfast"),
    ("RO", r"bez\s*stravy|\bro\b|room\s*only|\bos\b"),
]


def norm_board(text):
    if not text:
        return None
    t = strip_accents(str(text)).lower()
    for code, pat in _BOARD_PATTERNS:
        if re.search(pat, t):
            return code
    return None


# country code -> name prefixes (accent-free, lower case; Slovak, Czech, English and well-known resorts).
# Matched at a word start, so short names like "kuba" or "oman" don't fire inside other words.
_COUNTRIES = {
    "HR": ["chorvatsko", "croatia", "hrvatska"],
    "TR": ["turecko", "turkey", "turkiye"],
    "CY": ["cyprus", "kypr", "cypr"],
    "IT": ["taliansko", "italie", "italy", "italia", "sicilia", "sardinia", "sardinie", "sicilie"],
    "GR": ["grecko", "recko", "greece"],
    "ES": ["spanielsko", "spanelsko", "spain", "kanarske", "mallorca", "malorka", "tenerife", "gran canaria",
           "fuerteventura", "lanzarote", "ibiza", "menorca"],
    "MT": ["malta"],
    "PT": ["portugalsko", "portugal", "madeira"],
    "ME": ["cierna hora", "cerna hora", "montenegro"],
    "AL": ["albansko", "albanie", "albania"],
    "BG": ["bulharsko", "bulgaria"],
    "EG": ["egypt"],
    "TN": ["tunisko", "tunisia"],
    "SI": ["slovinsko", "slovenia"],
    "FR": ["francuzsko", "francie", "france", "korzika"],
    "MA": ["maroko", "morocco"],
    "PL": ["polsko", "poland", "polska"],
    "SK": ["slovensko", "slovakia"],
    "CZ": ["cesko", "ceska republika", "czech"],
    "AT": ["rakusko", "austria", "osterreich"],
    "HU": ["madarsko", "hungary", "balaton"],
    "DE": ["nemecko", "germany", "deutschland"],
    "RO": ["rumunsko", "romania"],
    "AE": ["spojene arabske emiraty", "arabske emiraty", "emiraty", "united arab emirates", "sae\\b", "uae\\b",
           "dubaj", "dubai", "abu dhabi", "ras al khaimah", "fujairah", "sharjah"],
    "OM": ["oman\\b", "omanu", "omansky", "salalah", "muscat", "maskat"],
    "JO": ["jordansko", "jordan", "akaba", "aqaba"],
    "MV": ["maldiv", "maledivy", "maldives"],
    "MU": ["mauricius", "mauritius"],
    "SC": ["seychel", "sejsel"],
    "LK": ["sri lanka", "srilanka"],
    "TH": ["thajsko", "thailand", "phuket", "krabi", "koh samui", "ko samui", "khao lak", "pattaya"],
    "ID": ["indonez", "bali\\b", "lombok"],
    "VN": ["vietnam", "phu quoc", "nha trang"],
    "TZ": ["tanzan", "zanzibar"],
    "KE": ["kena\\b", "kenya", "kenia", "mombasa", "diani"],
    "CV": ["kapverd", "cape verde", "cabo verde", "boa vista"],
    "DO": ["dominikansk", "dominican", "punta cana", "puerto plata", "bayahibe", "la romana"],
    "MX": ["mexiko", "mexico", "cancun", "riviera maya", "playa del carmen"],
    "CU": ["kuba\\b", "cuba\\b", "varadero", "havana", "habana"],
}
_COUNTRY_RX = [(code, re.compile(r"\b(?:" + "|".join(names) + ")")) for code, names in _COUNTRIES.items()]


def norm_country(text):
    """Country code from a free-text country/region name, or None."""
    if not text:
        return None
    t = strip_accents(str(text)).lower()
    if len(t) == 2 and t.upper() in _COUNTRIES:
        return t.upper()
    for code, rx in _COUNTRY_RX:
        if rx.search(t):
            return code
    return None


def parse_price(text):
    """'2 780 €' / '2.780,00 EUR' / 2780 -> 2780 (int) or None."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return int(round(text))
    t = re.sub(r"[^\d,.]", "", str(text))
    if not t:
        return None
    # thousands separators: dots or commas followed by exactly 3 digits
    t = re.sub(r"[.,](?=\d{3}(\D|$))", "", t)
    t = t.replace(",", ".")
    try:
        return int(round(float(t)))
    except ValueError:
        return None


def offer_id(source, hotel, date_from, nights, transport, departure):
    key = "|".join(str(x or "").lower() for x in (source, hotel, date_from, nights, transport, departure))
    return f"{source}:{hashlib.sha1(key.encode()).hexdigest()[:12]}"


# --- currency: ECB euro reference rates, fetched once per run -------------------------------------------------
# robots.txt of www.ecb.europa.eu (2026-11-01) only disallows some /*_content.<lang>.html pages and movie folders
# (Crawl-delay 5): the daily XML is allowed. One request per run, shared by every adapter (thread-safe).
ECB_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
FX_FALLBACK = {"CZK": 24.35}  # units per 1 EUR (ECB 2026-10-30: 24.353), used when the ECB file is unreachable
_fx = {}
_fx_lock = threading.Lock()


def parse_ecb(xml):
    """({currency: units per EUR}, 'YYYY-MM-DD' or None) from eurofxref-daily.xml."""
    rates = {c: float(r) for c, r in re.findall(r"currency=['\"]([A-Z]{3})['\"]\s+rate=['\"]([\d.]+)['\"]", xml)}
    m = re.search(r"time=['\"](\d{4}-\d\d-\d\d)['\"]", xml)
    return rates, m[1] if m else None


def eur_rate(cur):
    """(units of `cur` per 1 EUR, note for price_note) – the ECB reference rate of the day, else FX_FALLBACK."""
    with _fx_lock:
        if not _fx:
            try:
                rates, day = parse_ecb(get(ECB_URL, retries=1, delay=0.5))
                if not rates:
                    raise ValueError("no rates in the ECB file")
                _fx.update(rates=rates, day=day)
                print(f"[fx] ECB reference rates of {day}: CZK {rates.get('CZK')}")
            except Exception as e:
                print(f"[fx] ECB rates unavailable ({type(e).__name__} {str(e)[:100]}), using fallback {FX_FALLBACK}")
                _fx.update(rates={}, day=None)
        rate = _fx["rates"].get(cur)
        if rate:
            return rate, f"prepočet z {cur} kurzom ECB {rate:.3f}".replace(".", ",") + f" {cur}/€ ({_fx['day']})"
        rate = FX_FALLBACK[cur]
        return rate, f"prepočet z {cur} pevným kurzom {rate:.2f}".replace(".", ",") + f" {cur}/€ (kurz ECB nedostupný)"


def https_or_none(url):
    return url if isinstance(url, str) and url.startswith("https://") else None


# --- offers.json: offers of the extra parties stored as differences to the primary party's offer -----------------
# Every party has its own offers (prices depend on the party). An extra party's offer of the same hotel/term as a
# primary offer (id '<primary id>@<party id>') repeats hotel, url, image, place, … – in offers.json it keeps only
# the fields that differ plus "base": <primary id>; expand_offers() (and site/app.js) merge them back.
# A field the base has but the party's offer lacks is written as null.

def compact_offers(offers):
    full = {o["id"]: o for o in offers if "@" not in o["id"]}
    out = []
    for o in offers:
        base = full.get(o["id"].split("@")[0]) if "@" in o["id"] else None
        if not base:
            out.append(o)
            continue
        c = {"id": o["id"], "base": base["id"]}
        for k in list(base) + [k for k in o if k not in base]:
            if k == "id":
                continue
            v = o.get(k)
            if k not in base or base[k] != v:
                c[k] = v
        out.append(c)
    return out


def expand_offers(offers):
    """Inverse of compact_offers(); offers without "base" are returned as they are (copies)."""
    full = {o["id"]: o for o in offers if not o.get("base")}
    out = []
    for o in offers:
        b = full.get(o.get("base")) if o.get("base") else None
        if o.get("base") and not b:
            continue  # base missing (never written that way): unusable
        e = dict(b, **o) if b else dict(o)
        e.pop("base", None)
        out.append(e)
    return out


# --- hotel facilities the agencies' result cards show (used by the Side tab, side.py) ---------------------------------
# Compact codes, stored as offer["fac"] (sorted list) only when something matched:
#   aq = aquapark / water slides, kc = kids club / animation, pl = directly on the beach, fr = family room (room name)
_FAC = {
    "aq": r"aqua\s*park|aquapark|tobog[a]?n|water\s*slide|wasserrutsch|rutschen|rutsche\b|wasserpark|vodn[ýy] park",
    "kc": r"detsk\w*\s+klub|klub\s+detsk\w*|mini\s*-?\s*club|mini\s*-?\s*klub|kids?\s*club|kinderclub|kinderbetreuung|"
          r"planet\s*fun|anim[aá]ci|anima[čc]n|anim[aá]tor|unterhaltung|animation|entertainment",
    "pl": r"priamo (na|pri) (piesočnatej |piesocnatej )?pl[aá][žz]i|beachfront|direkt am strand|direkte strandlage",
    "fr": r"rodinn\w*\s+(izb|apart|suit)|family\s*(room|suite|apart)|famil(ien|y)\s*zimmer|familienzimmer|famil\w*\s*suite|"
          r"rodinn\w*\s+pokoj|\bfamily\b|\bfamilien",
}
_FAC_RX = {k: re.compile(v, re.I) for k, v in _FAC.items()}


def facilities(text, only=None):
    """Sorted facility codes found in a card's text (see _FAC), e.g. ['aq', 'kc']."""
    t = str(text or "")
    return sorted(k for k, rx in _FAC_RX.items() if (only is None or k in only) and rx.search(t))


# --- hotel photos: one compact map per hotel in offers.json instead of one image per offer ---------------------------
# Adapters may give an offer "photos" (list of https URLs, the listing/API data they already fetch – no extra request);
# "image" stays the cover. run.py pack_photos() moves them into offers.json "photos": {photo_key: [url, …]} (≤ PHOTOS_MAX
# per hotel, merged over every offer/source of the hotel) and drops an offer's "image" when it is the hotel's first photo.
# The 2nd+ URLs of a hotel are stored relative to its first one (same folder: "b.jpg", same host: "/x/b.jpg"); readers
# resolve them like a browser does (urljoin / new URL(rel, first)). site/app.js photoKey() must match photo_key().
PHOTOS_MAX = 5
_PK_DROP = re.compile(r"[̀-ͯ]")
_PK_KEEP = re.compile(r"[^a-z0-9]")


def photo_key(hotel, country_code=None):
    """'Hotel Süral Saray', 'TR' -> 'hotelsuralsaray|TR' (lower case, NFKD without accents, letters and digits only)."""
    s = _PK_KEEP.sub("", _PK_DROP.sub("", unicodedata.normalize("NFKD", str(hotel or "").lower())))
    return f"{s}|{(country_code or '').upper()}"


def photo_list(*groups, limit=PHOTOS_MAX):
    """Unique https photo URLs (in order) from URLs or lists of URLs; the same picture on another host of the same
    agency group (img.kartago.sk / img.fischer.sk) counts once (compared by path + query)."""
    out, seen = [], set()
    for g in groups:
        for u in (g if isinstance(g, (list, tuple)) else [g]):
            u = https_or_none(u.strip() if isinstance(u, str) else u)
            if not u or len(u) > 500 or any(c in u for c in ' "<>\\'):
                continue
            p = urlsplit(u)
            k = (p.path, p.query)
            if k in seen:
                continue
            seen.add(k)
            out.append(u)
            if len(out) >= limit:
                return out
    return out


def _rel(u, first):
    a, b = urlsplit(u), urlsplit(first)
    if a.netloc != b.netloc or a.fragment:
        return u
    q = "?" + a.query if a.query else ""
    folder = b.path.rsplit("/", 1)[0] + "/"
    if a.path.startswith(folder) and "/" not in a.path[len(folder):]:
        name = a.path[len(folder):]
        if name and ":" not in name and not name.startswith((".", "?", "#")):
            return name + q
    return a.path + q if a.path.startswith("/") and not a.path.startswith("//") else u


def resolve_photos(lst):
    """Stored list (first absolute, others maybe relative) -> absolute https URLs."""
    from urllib.parse import urljoin
    if not lst or not https_or_none(lst[0]):
        return []
    return [u for u in (lst[0], *(urljoin(lst[0], x) for x in lst[1:] if isinstance(x, str))) if https_or_none(u)]


def pack_photos(offers, limit=PHOTOS_MAX):
    """(offers without "photos" and without an "image" equal to the hotel's first photo, {photo_key: [stored urls]}).
    The input offers are not changed."""
    by = {}
    for o in offers:
        k = photo_key(o.get("hotel"), o.get("country_code"))
        by[k] = photo_list(by.get(k, []), o.get("image"), o.get("photos") or [], limit=limit)
    photos = {k: [v[0]] + [_rel(u, v[0]) for u in v[1:]] for k, v in by.items() if v}
    out = []
    for o in offers:
        c = dict(o)
        c.pop("photos", None)
        first = by.get(photo_key(o.get("hotel"), o.get("country_code")))
        if c.get("image") and first and c["image"] == first[0]:
            c.pop("image")
        out.append(c)
    return out, photos


def unpack_photos(offers, photos):
    """Inverse of pack_photos() for offers read back from an older offers.json: "image" (cover) and "photos"."""
    out = []
    for o in offers:
        c = dict(o)
        lst = resolve_photos((photos or {}).get(photo_key(o.get("hotel"), o.get("country_code"))) or [])
        if lst:
            if not c.get("image"):
                c["image"] = lst[0]
            c["photos"] = lst
        out.append(c)
    return out
