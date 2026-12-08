"""Tab "🏷️ Akcie": promo page parsers (trimmed real pages fetched from GitHub runners on 2026-12-08), deadline
parsing, the daily cache and the weekly digest section."""
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

import notify
import promos

FIX = Path(__file__).parent / "fixtures" / "promos"
TODAY = date(2026, 12, 8)
NOW = datetime(2026, 12, 8, 9, 30, tzinfo=timezone.utc)
PAGES = {
    "https://www.satur.sk/": "satur_home", "https://www.satur.sk/first-minute": "satur_first_minute",
    "https://www.satur.sk/last-minute": "satur_last_minute", "https://www.cedok.sk/": "cedok_home",
    "https://www.cedok.sk/first-minute/": "cedok_first_minute", "https://www.cedok.sk/last-minute/": "cedok_last_minute",
    "https://www.cedok.sk/zlava-v-appke/": "cedok_zlava_v_appke", "https://www.itaka.cz/last-minute/": "itaka_last_minute",
    "https://www.kartago.sk/first-minute": "kartago_first_minute", "https://www.fischer.sk/first-minute": "fischer_first_minute",
    "https://www.ruefa.at/urlaub/fruehbucher": "ruefa_fruehbucher", "https://www.billareisen.at/Specials.html": "billa_specials",
    "https://www.billareisen.at/Specials/Fruehbucher.html": "billa_fruehbucher",
}


class Fake:
    def __init__(self):
        self.urls = []

    def __call__(self, url):
        self.urls.append(url)
        return (FIX / (PAGES[url] + ".html")).read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def doc():
    d, fetched = promos.build(get=Fake(), now=NOW, force=True)
    assert fetched
    return d


def agency(doc, aid):
    return next(a for a in doc["agencies"] if a["id"] == aid)


def by_name(a, part):
    return next(p for p in a["promos"] if part in p["name"])


# --- deadlines --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("1 000 detí za 1€ · len do 15.12.", date(2026, 12, 15)),
    ("Rezervujte do 31. 3. 2027", date(2027, 3, 31)),
    ("Platí pre zájazdy na letnú sezónu 2027 zakúpené najneskôr do 31.12.2026 vrátane.", date(2026, 12, 31)),
    ("Last minute, len do 5.1.", date(2027, 1, 5)),                       # no year, already past this year -> next
    ("Buchbar bis 18.12.2026", date(2026, 12, 18)),
    ("Frühbucher bis 31.01.27", date(2027, 1, 31)),
    ("Superbonus sichern - nur bis 14.12.", date(2026, 12, 14)),
    ("Sleva platí do 31. ledna 2027", date(2027, 1, 31)),                  # Czech month name
    ("Akcia platí do 28. februára 2027", date(2027, 2, 28)),               # Slovak month name
    ("Aktion gültig bis 15. Jänner 2027", date(2027, 1, 15)),              # Austrian German
    ("Frühbucher bis 3. März 2027", date(2027, 3, 3)),
    # travel / payment dates are not the deadline
    ("Buchen Sie bis 31.01.2027 für den Reisezeitraum 01.05. bis 31.10.2027", date(2027, 1, 31)),
    ("kúpa od 01.08.2026 do 30.11.2026 s termínom nástupu od 15.05.2027 do 16.10.2027", date(2026, 11, 30)),
    ("Druhá záloha je splatná najneskôr do 10. 3. 2027. Pri kúpe do 31.12.2026 záloha 50 EUR", date(2026, 12, 31)),
])
def test_parse_deadline(text, expected):
    assert promos.parse_deadline(text, TODAY)[0] == expected


@pytest.mark.parametrize("text", ["2 deti do 13 r. zdarma", "Kind bis 14 J. gratis", "termín nástupu do 16.10.2027",
                                  "Zľavnená cena 949 eur", ""])
def test_no_deadline(text):
    assert promos.parse_deadline(text, TODAY) == (None, None)


def test_kinds_pct_eur():
    assert promos.kinds_of("First minute Leto 2027") == ["fm"]
    assert promos.kinds_of("Frühbucherrabatt 2027") == ["fm"]
    assert promos.kinds_of("Last-Minute-Urlaub") == ["lm"]
    assert promos.kinds_of("1 000 detí za 1€. Záloha len 100€.") == ["kids"]
    assert promos.kinds_of("Hotels mit bis zu 100% Kinderermäßigung") == ["kids"]
    assert promos.kinds_of("Turecká SEAzóna") == ["other"]
    assert promos.max_pct("Jetzt bis zu 50% Rabatt sichern") == 50
    assert promos.max_pct("First Minute zľavy až 35 %") == 35
    assert promos.max_pct("98,1 % unserer Kund:innen möchten wieder buchen") is None
    assert promos.max_pct("Hotels mit bis zu 100% Kinderermäßigung") is None
    assert promos.max_eur("Zľava 100€ na vybrané hotely") == 100
    assert promos.max_eur("Jetzt bis zu € 400,- Rabatt sichern") == 400
    assert promos.max_eur("Jetzt ab € 2.199,- pro Person") is None
    assert promos.max_eur("zálohu len 100,- EUR") is None


# --- agencies ---------------------------------------------------------------------------------------------------

def test_satur(doc):
    a = agency(doc, "satur")
    assert a["status"] == "ok" and a["requests"] == 3
    fm = by_name(a, "1 000 detí")
    assert fm["kinds"] == ["fm", "kids"] and fm["deadline"] == "2026-12-15"
    assert fm["url"] == "https://www.satur.sk/first-minute"
    assert "zálohu len 100,- EUR" in fm["conditions"] and fm["page_max_pct"] == 40 and fm["kids_offers"] == 4
    sea = by_name(a, "SEAzóna")
    assert sea["max_eur"] == 100 and sea["deadline"] == "2026-12-14" and sea["kinds"] == ["other"]
    lm = by_name(a, "Last minute")
    assert lm["kinds"] == ["lm"] and lm["page_max_pct"] == 40
    assert not any("Omán" in p["name"] for p in a["promos"])  # a plain destination tile is no promotion


def test_satur_card_price_ignores_hidden_label():
    from adapters import satur
    cards = satur.parse_cards((FIX / "satur_first_minute.html").read_text(encoding="utf-8"))
    assert (cards[0]["price_person"], cards[0]["price_person_original"]) == (949, 1582)


def test_cedok_itaka(doc):
    a = agency(doc, "cedok")
    assert a["requests"] == 4
    fm, lm, app = by_name(a, "First Minute"), by_name(a, "Last Minute"), by_name(a, "appke")
    assert fm["name"] == "First Minute – Leto 2027" and fm["count"] == 1225 and fm["page_max_pct"] == 21
    assert lm["kinds"] == ["lm", "kids"] and lm["count"] == 2204 and "Pobyt až pre 2 deti zdarma" in lm["conditions"]
    assert app["max_pct"] == 8 and app["url"] == "https://www.cedok.sk/zlava-v-appke/" and "fm" in app["kinds"]
    it = agency(doc, "itaka")["promos"][0]
    assert it["kinds"] == ["lm"] and it["count"] == 2324 and it["page_max_pct"] == 63


def test_dertour(doc):
    for aid in ("kartago", "fischer"):
        a = agency(doc, aid)
        fm = by_name(a, "First minute")
        assert a["requests"] == 1 and fm["kinds"] == ["fm", "kids"] and fm["deadline"] == "2026-12-31"
        assert "Najnižšia záloha len 50 EUR" in fm["conditions"] and "Pobyt pre dieťa zadarmo" in fm["conditions"]
        lm = by_name(a, "Last minute")
        assert lm["from"] == "link" and lm["url"].endswith("/last-minute")


def test_billa_ruefa(doc):
    b = agency(doc, "billa_reisen")
    assert b["promos"][0]["name"] == "Frühbucherrabatt 2027" and b["promos"][0]["max_pct"] == 50
    assert by_name(b, "Kinderermäßigung")["kinds"] == ["kids"]
    win = by_name(b, "Gewinnen")
    assert win["deadline"] == "2027-01-31"  # not the travel period 01.05.–31.10.2027
    assert by_name(b, "Monatssparer")["max_eur"] == 400
    assert not any("Gutschein" in p["name"] or "Top Wahl" in p["name"] for p in b["promos"])
    r = agency(doc, "ruefa")
    fm = by_name(r, "Frühbucher")
    assert fm["kinds"] == ["fm"] and fm["deadline"] is None  # the cruise 'Superbonus … bis 14.12.' is not this promo
    assert "Flex-Tarif: flexibel umbuchen/stornieren" in fm["conditions"]


def test_link_only_and_limits(doc):
    for aid in ("invia", "tui_at", "tiptravel", "koala", "hydrotour"):
        a = agency(doc, aid)
        assert a["status"] == "link" and a["requests"] == 0 and a["note"] and a["promos"][0]["from"] == "link"
    assert agency(doc, "tui_at")["promos"][0]["url"] == "https://www.tui.at/"
    for a in doc["agencies"]:
        assert a["requests"] <= promos.MAX_REQUESTS
        for p in a["promos"]:
            assert p["url"] is None or p["url"].startswith("https://")


def test_expired_and_http_dropped():
    out = promos.finalize([promos.make_promo("Stará akcia", "len do 30.11.2026", "https://x.sk/a", TODAY),
                           promos.make_promo("Nová akcia", "len do 15.12.", "http://x.sk/b", TODAY)], TODAY)
    assert [p["name"] for p in out] == ["Nová akcia"] and out[0]["url"] is None


def test_request_cap():
    def greedy(fetch, today):
        for i in range(10):
            fetch(f"https://example.com/{i}")
        return []
    row = promos.fetch_agency("x", "X", "https://example.com", greedy, None, lambda u: "", TODAY)
    assert row["status"] == "error" and row["requests"] == promos.MAX_REQUESTS


# --- daily cache ----------------------------------------------------------------------------------------------------

def test_daily_cache(doc):
    fake = Fake()
    later = datetime(2026, 12, 8, 16, 0, tzinfo=timezone.utc)  # evening run, same day in Bratislava
    again, fetched = promos.build(get=fake, now=later, prev=doc)
    assert not fetched and again is doc and fake.urls == []
    nextday = datetime(2026, 12, 8, 23, 30, tzinfo=timezone.utc)  # 00:30 on 9 Dec in Bratislava
    fresh, fetched = promos.build(get=fake, now=nextday, prev=doc)
    assert fetched and fresh["day"] == "2026-12-09" and fake.urls
    old = dict(doc, v=promos.VERSION - 1)  # parsers changed -> today's cache is not reused
    assert promos.build(get=Fake(), now=later, prev=old)[1]


def test_failing_agency_keeps_previous_promos(doc):
    def boom(url):
        raise OSError("429 Too Many Requests")
    nextday = datetime(2026, 12, 9, 6, 0, tzinfo=timezone.utc)
    d, _ = promos.build(get=boom, now=nextday, prev=doc)
    s = agency(d, "satur")
    assert s["status"] == "error" and "429" in s["error"] and s["stale_since"] == "2026-12-08"
    assert any("SEAzóna" in p["name"] for p in s["promos"])
    week = datetime(2026, 12, 20, 6, 0, tzinfo=timezone.utc)  # older than STALE_DAYS: dropped
    assert agency(promos.build(get=boom, now=week, prev=d)[0], "satur")["promos"] == []


def test_main_writes_once_a_day(tmp_path, monkeypatch, doc):
    out = tmp_path / "promos.json"
    out.write_text(json.dumps(dict(doc, day=promos.today_local().isoformat())), encoding="utf-8")
    monkeypatch.setattr(promos, "OUT", out)
    monkeypatch.setattr(promos.common, "get", lambda *a, **k: pytest.fail("no request when fetched today"))
    promos.main()
    assert json.loads(out.read_text())["agencies"]


# --- weekly digest ----------------------------------------------------------------------------------------------------

def test_digest_ending_promos(doc):
    rows = promos.ending_soon(doc, TODAY)
    names = [p["name"] for _, p in rows]
    assert names[0] == "Turecká SEAzóna" and "Frühbucherrabatt 2027" not in names  # no deadline
    assert all(p["deadline"] <= "2026-12-22" for _, p in rows)
    o = {"id": "a", "price_total": 2500, "board": "AI", "hotel": "Ha", "url": "https://x/a", "place": "Side",
         "country": "Turecko", "date_from": "2027-07-10", "nights": 7, "transport": "flight", "departure": "BTS",
         "source_name": "T", "score": 50}
    _, body = notify.digest({"offers": [o]}, {"offers": [o]}, 3000, promos=doc, today="2026-12-08")
    assert "### 🏷️ Končiace akcie" in body
    assert "**Satur.sk** – [Turecká SEAzóna](https://www.satur.sk/dovolenka/turecko) · do 14. 12. 2026 (ešte 6 dní)" in body
    assert "First minute, Deti zdarma" in body
    _, body = notify.digest({"offers": [o]}, {"offers": [o]}, 3000, promos=doc, today="2027-02-01")
    assert "Končiace akcie" not in body
    _, body = notify.digest({"offers": [o]}, {"offers": [o]}, 3000)
    assert "Končiace akcie" not in body
