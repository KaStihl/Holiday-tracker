"""TEMPORARY diagnostics for the promotions tab: fetch a few promo pages per agency (robots enforced by
common.get), print structure to the job log only. Deleted when the feature is done."""
import base64, gzip, json, os, re, sys
from urllib.parse import urljoin, urlsplit
sys.path.insert(0, "scraper")
import common
from bs4 import BeautifulSoup

MODE = os.environ.get("PROBE_MODE", "scan")
KW = re.compile(r"first|last|minute|akci|zlav|zľav|fr[uü]hbuch|fruehbuch|angebot|aktion|deal|sale|gutschein|kinder|deti|zdarma|gratis", re.I)
AGENCIES = json.loads(os.environ.get("PROBE_URLS") or "{}")


def show(url, html):
    soup = BeautifulSoup(html, "lxml")
    print("  title:", (soup.title.string or "").strip()[:150] if soup.title else None)
    md = soup.find("meta", attrs={"name": "description"})
    print("  meta:", (md.get("content") or "")[:200] if md else None)
    for s in soup.find_all("script", type="application/ld+json")[:3]:
        print("  ld+json:", (s.string or "")[:300].replace("\n", " "))
    nd = soup.find("script", id="__NEXT_DATA__")
    if nd:
        try:
            j = json.loads(nd.string)
            print("  __NEXT_DATA__ page:", j.get("page"), "pageProps keys:", list((j.get("props") or {}).get("pageProps", {}).keys())[:20])
        except Exception as e:
            print("  __NEXT_DATA__ err", e)
    for h in soup.find_all(["h1", "h2", "h3"])[:30]:
        t = " ".join(h.get_text(" ").split())
        if t:
            print(f"  {h.name}: {t[:140]}")
    for sc in soup(["script", "style", "noscript", "svg"]):
        sc.decompose()
    text = [" ".join(x.split()) for x in soup.get_text("\n").split("\n")]
    text = [t for t in text if t]
    hits = [t for t in text if re.search(r"%|\bdo\s+\d|\bbis\b|zdarma|gratis|záloh|zaloh|anzahl|storn|garanc|\d{1,2}\.\s?\d{1,2}\.\s?\d{4}", t, re.I)]
    seen = set()
    for t in hits[:60]:
        if t not in seen:
            seen.add(t)
            print("  txt:", t[:200])
    links = []
    for a in soup.find_all("a", href=True):
        t = " ".join(a.get_text(" ").split())[:80]
        if KW.search(a["href"]) or KW.search(t):
            links.append((urljoin(url, a["href"]), t))
    for l in list(dict.fromkeys(links))[:40]:
        print("  link:", l[0][:160], "|", l[1])
    print("  text lines:", len(text), "size:", len(html))


def dump(url, html):
    """trimmed page (no scripts except JSON ones, no style/svg) as base64 gzip for offline fixtures"""
    soup = BeautifulSoup(html, "lxml")
    for sc in soup(["style", "svg", "noscript", "link", "iframe"]):
        sc.decompose()
    for sc in soup("script"):
        if sc.get("type") not in ("application/ld+json", "application/json") and sc.get("id") != "__NEXT_DATA__":
            sc.decompose()
    for t in soup.find_all(True):
        for k in list(t.attrs):
            if k.startswith("data-") and k not in ("data-date", "data-deadline") or k in ("style", "srcset", "sizes"):
                del t.attrs[k]
    b = base64.b64encode(gzip.compress(str(soup).encode())).decode()
    print(f"DUMP-BEGIN {url} {len(b)}")
    for i in range(0, len(b), 2000):
        print("DUMP " + b[i:i + 2000])
    print("DUMP-END")


for ag, urls in AGENCIES.items():
    print(f"===== {ag}")
    for url in urls:
        try:
            ok = common.allowed(url)
        except Exception as e:
            ok = f"robots err {e}"
        print(f"--- {url} robots_allowed={ok}")
        if ok is not True:
            continue
        try:
            r = common.session().get(url, timeout=30)
            print("  status", r.status_code, "final", r.url, "ctype", r.headers.get("content-type"), "server", r.headers.get("server"))
            if r.ok:
                if MODE in ("dump", "both"):
                    dump(r.url, r.text)
                if MODE in ("scan", "both"):
                    show(r.url, r.text)
            import time; time.sleep(2)
        except Exception as e:
            print("  ERR", type(e).__name__, str(e)[:200])
