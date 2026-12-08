"""Bundle site/ + site/data/offers.json (+ side.json, tab "Side – hotely pri pláži"; promos.json, tab "🏷️ Akcie") into one
self-contained dovolenka.html (opens offline by double-click).

    python scraper/build_html.py
"""

import base64
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
OUT = ROOT / "dovolenka.html"


def build(site=SITE, out=OUT):
    html = (site / "index.html").read_text(encoding="utf-8")
    css = (site / "style.css").read_text(encoding="utf-8")
    js = (site / "app.js").read_text(encoding="utf-8")
    side_js = (site / "side.js").read_text(encoding="utf-8")
    promos_js = (site / "promos.js").read_text(encoding="utf-8")
    tabs_js = (site / "tabs.js").read_text(encoding="utf-8")
    data = json.loads((site / "data" / "offers.json").read_text(encoding="utf-8"))
    try:  # tab "Side – hotely pri pláži" (scraper/side.py); without it the tab says there is no data yet
        side = json.loads((site / "data" / "side.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        side = None
    try:  # tab "🏷️ Akcie" (scraper/promos.py); without it the tab says the promotions are not fetched yet
        promos = json.loads((site / "data" / "promos.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        promos = None
    # "</" would end the <script> element early; JSON allows it escaped.
    promos_blob = json.dumps(promos, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    side_blob = json.dumps(side, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = html.replace('<link rel="stylesheet" href="style.css">', f"<style>\n{css}\n</style>")
    html = html.replace('<link rel="icon" href="/favicon-32x32.png" sizes="32x32">\n', "")
    # icons inline, so the single offline file (and Cloudflare's copy of it) shows the palm in tabs/home screen
    icons = site / "icons"
    if (icons / "palm.svg").exists():
        svg = base64.b64encode((icons / "palm.svg").read_bytes()).decode()
        html = html.replace('href="icons/palm.svg"', f'href="data:image/svg+xml;base64,{svg}"')
    if (icons / "palm-32.png").exists():
        png32 = base64.b64encode((icons / "palm-32.png").read_bytes()).decode()
        html = html.replace('href="icons/palm-32.png"', f'href="data:image/png;base64,{png32}"')
    if (icons / "apple-touch-icon.png").exists():
        png = base64.b64encode((icons / "apple-touch-icon.png").read_bytes()).decode()
        html = html.replace('href="icons/apple-touch-icon.png"', f'href="data:image/png;base64,{png}"')
    html = html.replace(
        '<script src="app.js" defer></script>',
        f'<script id="offers-data" type="application/json">{blob}</script>\n<script>\n{js}\n</script>',
    )
    html = html.replace(
        '<script src="side.js" defer></script>',
        f'<script id="side-data" type="application/json">{side_blob}</script>\n<script>\n{side_js}\n</script>',
    )
    html = html.replace(
        '<script src="promos.js" defer></script>',
        f'<script id="promos-data" type="application/json">{promos_blob}</script>\n<script>\n{promos_js}\n</script>',
    )
    html = html.replace('<script src="tabs.js" defer></script>', f'<script>\n{tabs_js}\n</script>')
    out.write_text(html, encoding="utf-8")
    # tiny file the page fetches from GitHub to tell a downloaded (older) copy that newer data exists
    (site / "data" / "version.json").write_text(json.dumps({"generated_at": data.get("generated_at")}), encoding="utf-8")
    return out


if __name__ == "__main__":
    print(f"wrote {build()}")
