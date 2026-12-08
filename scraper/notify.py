"""Build the weekly e-mail digest: best offers now + what changed since the last digest.

    python scraper/notify.py site/data/digest_snapshot.json site/data/offers.json OUT.md [YYYY-MM-DD]

Writes OUT.md (first line = title, then Markdown, Slovak) and refreshes the snapshot, so next week's
digest compares against this one. The workflow runs it once a week (Monday morning) and turns OUT.md
into a GitHub issue (GitHub e-mails the repo owner) and, if SMTP secrets are set, a plain e-mail.
"""

import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import CONFIG, party_label, party_short, party_size  # noqa: E402
from watch import match  # noqa: E402

DROP_EUR = 50
MAX_ROWS = 10
TOP = 10
SITE = "https://holiday-tracker.ferdinand-fojtlin.workers.dev/"
DOWNLOAD = "https://github.com/KaStihl/Holiday-tracker/blob/main/dovolenka.html"


def load(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


BOARD = {"UAI": "Ultra All Inclusive", "AI": "All Inclusive", "FB": "plná penzia", "HB": "polpenzia",
         "BB": "raňajky", "RO": "bez stravy"}


def eur(n):
    return f"{n:,}".replace(",", "\u00a0") + "\u00a0€"


def row(o, extra=""):
    """One offer as a two-line card: tables with 7 columns are unreadable in phone mail apps."""
    where = ", ".join(x for x in (o.get("place"), o.get("country")) if x)
    y, m, d = o["date_from"].split("-")
    how = f"✈️ {o.get('departure') or ''}".strip() if o["transport"] == "flight" else "🚗 autom" + (" 🐕" if o.get("pets_allowed") else "")
    stars = " " + "★" * int(o["stars"]) if o.get("stars") else ""
    exact = " ✓" if o.get("price_exact") else ""
    st = (o.get("verified") or {}).get("status")
    if o.get("price_verified"):
        exact += f" → overené {eur(o['price_verified'])}"
    elif st == "unavailable":
        exact += " ✗ nedostupné"
    return (f"- **{eur(o['price_total'])}**{exact}{extra} · [{o['hotel']}]({o['url']}){stars}  \n"
            f"  {where} · {int(d)}.\u00a0{int(m)}.\u00a0{y} · {o['nights']}\u00a0nocí · "
            f"{BOARD.get(o.get('board'), '?')} · {how} · {o['source_name']}")


def _day(iso):
    try:
        y, m, d = str(iso)[:10].split("-")
        return f"{int(d)}.\u00a0{int(m)}."
    except ValueError:
        return ""


def verify_text(o):
    """Verification line of an offer (Ruefa's own availability check, see run.py run_verify), Slovak."""
    v = o.get("verified") or {}
    st, when = v.get("status"), _day(v.get("checked_at"))
    when = f" {when}" if when else ""
    if st == "available":
        if o.get("price_verified") and o["price_verified"] > o["price_total"]:
            return (f"⚠ za {eur(o['price_total'])} nedostupné – overené{when}: dostupné od "
                    f"**{eur(o['price_verified'])}**" + (f" ({v['room']})" if v.get("room") else ""))
        return f"✓ overené{when}: dostupné od **{eur(o.get('price_verified') or o['price_total'])}**"
    if st == "on_request":
        return "⚠ len na vyžiadanie" + (f" (overené{when})" if when else " (podľa cestovky)")
    if st == "unavailable":
        return (f"✗ overené{when}: nedostupné" +
                (f" (skúšaných {v['checked']} najlacnejších možností)" if v.get("partial") and v.get("checked") else ""))
    return "? cena neoverená (len cena z ponuky cestovky)"


def bookable_key(o):
    """Watched-hotel choice: bookable (or unverified) offers first, by their verified/listing price."""
    st = (o.get("verified") or {}).get("status")
    return (st == "unavailable", o.get("price_verified") or o["price_total"])


def boards_title(boards):
    if set(boards) <= {"AI", "UAI"}:
        return "All Inclusive"
    return " / ".join(BOARD.get(b, b) for b in boards)


def watched_best(offers, cfg=CONFIG):
    """{term: cheapest current offer} for every watched hotel (any board, also above price_cap); None = no offer."""
    best = {t: None for t in cfg.get("watched") or []}
    for o in offers:
        t = o.get("watched") if o.get("watched") in best else match(o.get("hotel"), cfg.get("watched"), o.get("country_code"))
        if t and (best[t] is None or bookable_key(o) < bookable_key(best[t])):
            best[t] = o
    return best


def watched_section(prev, offers, cfg=CONFIG):
    """'⭐ Sledované hotely' lines: cheapest offer per watched term and its change since the previous digest."""
    terms = cfg.get("watched") or []
    if not terms:
        return []
    old = prev.get("watched") or {}
    parts = ["### ⭐ Sledované hotely", ""]
    for t, o in watched_best(offers, cfg).items():
        if o is None:
            parts.append(f"- **{t}**: zatiaľ bez ponuky" + (" (minulý týždeň bola)" if old.get(t) else ""))
            continue
        was = old.get(t)
        if not was:
            change = " · 🆕 nová" if prev.get("offers") else ""
        elif bool(was.get("price_exact")) != bool(o.get("price_exact")):
            change = f" · minule {eur(was['price_total'])} (iný typ ceny)"
        else:
            d = o["price_total"] - was["price_total"]
            change = (f" · 📉 −{eur(-d)}" if d < 0 else f" · 📈 +{eur(d)}" if d > 0 else " · bez zmeny")
        cap = " · ⚠ nad strop" if o["price_total"] > cfg["price_cap"] else ""
        parts.append(f"- **{t}**{change}{cap}")
        parts.append(row(o).replace("- ", "  ", 1))
        parts[-1] += "  \n  " + verify_text(o)
    return parts + [""]


def primary_offers(cur, cfg=CONFIG):
    """Offers of the primary (default) party only – the digest is about that party. Older files have no "party"."""
    default = (cur.get("criteria") or {}).get("default_party") or cfg.get("party_id")
    return [o for o in cur.get("offers", []) if not o.get("base") and (o.get("party") or default) == default]


def parties_line(cfg=CONFIG):
    """'Prehľad je pre hlavnú skupinu …' when nastavenia.yml has more parties, else None."""
    parties = cfg.get("parties") or []
    if len(parties) < 2:
        return None
    others = ", ".join(f"„{p['nazov']}“" for p in parties[1:])
    return (f"👥 Prehľad je len pre hlavnú skupinu „{parties[0]['nazov']}“ ({party_label(cfg)}). "
            f"Ceny pre {others} nájdete v dovolenka.html (prepínač 👥 Osoby).")


KIND_LABEL = {"fm": "First minute", "lm": "Last minute", "kids": "Deti zdarma"}


def _days_word(n):
    return "deň" if n == 1 else "dni" if 2 <= n <= 4 else "dní"


def promos_section(promos, today, days=14):
    """'🏷️ Končiace akcie': agency promotions (site/data/promos.json) ending within `days` days of today."""
    from promos import ending_soon
    if isinstance(today, str):
        today = date.fromisoformat(today[:10])
    rows = ending_soon(promos, today, days)
    if not rows:
        return []
    out = ["", f"### 🏷️ Končiace akcie ({len(rows)})", ""]
    for agency, p in rows[:MAX_ROWS]:
        d = date.fromisoformat(p["deadline"])
        left = (d - today).days
        when = "posledný deň" if left == 0 else f"ešte {left}\u00a0{_days_word(left)}"
        bits = [KIND_LABEL[k] for k in p.get("kinds", []) if k in KIND_LABEL]
        if p.get("max_pct"):
            bits.append(f"až −{p['max_pct']}\u00a0%")
        elif p.get("max_eur"):
            bits.append(f"až −{eur(p['max_eur'])}")
        name = p["name"].replace("[", "(").replace("]", ")")
        title = f"[{name}]({p['url']})" if p.get("url") else name
        out.append(f"- **{agency}** – {title} · do {d.day}.\u00a0{d.month}.\u00a0{d.year} ({when})"
                   + (" · " + ", ".join(bits) if bits else ""))
    return out


def digest(prev, cur, budget, cfg=CONFIG, promos=None, today=None):
    """Returns (title, markdown). prev is the snapshot of the previous digest ({} on the first one).
    Only the primary party's offers (first of 'skupiny') count; the snapshot keeps only those too.
    promos (site/data/promos.json) adds '🏷️ Končiace akcie' – promotions ending within 14 days of today."""
    old = {o["id"]: o for o in prev.get("offers", [])}
    offers = primary_offers(cur, cfg)
    first_run = not old
    ai = [o for o in offers if o.get("board") in cfg["boards_preferred"] and o["price_total"] <= budget]
    new = [] if first_run else [o for o in ai if o["id"] not in old]
    # a switch between the per-person approximation and the exact party price is not a price drop
    drops = [o for o in offers if o["id"] in old and o["price_total"] <= budget * 1.1
             and bool(o.get("price_exact")) == bool(old[o["id"]].get("price_exact"))
             and old[o["id"]]["price_total"] - o["price_total"] >= DROP_EUR]
    top = sorted(ai, key=lambda o: (-o.get("score", 0), o["price_total"]))[:TOP]
    new.sort(key=lambda o: (-o.get("score", 0), o["price_total"]))
    drops.sort(key=lambda o: o["price_total"] - old[o["id"]]["price_total"])

    line = parties_line(cfg)
    parts = ([line, ""] if line else []) + watched_section(prev, offers, cfg)
    parts += [f"### ⭐ Top {len(top)} ponúk {boards_title(cfg['boards_preferred'])} do {eur(budget)} ({len(ai)} spolu)", ""]
    parts += [row(o) for o in top] or ["Zatiaľ žiadna."]
    if drops:
        parts += ["", f"### 📉 Zlacnené za týždeň o {DROP_EUR} € a viac ({len(drops)})", ""]
        parts += [row(o, f" (−{eur(old[o['id']]['price_total'] - o['price_total'])})") for o in drops[:MAX_ROWS]]
    if new:
        parts += ["", f"### 🆕 Nové za týždeň ({len(new)})", ""] + [row(o) for o in new[:MAX_ROWS]]
    if not first_run and not drops and not new:
        parts += ["", "Za týždeň nepribudlo nič nové do budgetu a nič výrazne nezlacnelo."]
    if max(len(new), len(drops)) > MAX_ROWS:
        parts += ["", "…a ďalšie – všetky sú v dovolenka.html."]
    if promos:
        parts += promos_section(promos, today or date.today())

    shown = top + drops[:MAX_ROWS] + new[:MAX_ROWS]
    exact_src = sorted({o["source_name"] for o in shown if o.get("price_exact")})
    who, n, short = party_label(cfg, "gen"), party_size(cfg), party_short(cfg)
    if exact_src:
        note = (f"Ceny sú za {who}. ✓ = presná cena {short} priamo od cestovky ({', '.join(exact_src)}). "
                f"Ostatné sú orientačne cena za osobu pri 2 dospelých × {n} – pred rezerváciou overte u cestovky.")
    else:
        note = (f"Ceny sú za {who}, orientačne cena za osobu pri 2 dospelých × {n} – "
                "pred rezerváciou overte u cestovky.")
    parts += ["", "---", note,
              "", f"📄 Všetky ponuky: [holiday-tracker na Cloudflare]({SITE}) · offline súbor: [dovolenka.html]({DOWNLOAD})"]

    bits = [f"od {eur(min(o['price_total'] for o in ai))}"] if ai else ["bez ponúk do budgetu"]
    bits += ([f"{len(new)}× nová"] if new else []) + ([f"{len(drops)}× zlacnenie"] if drops else [])
    return "Dovolenka – týždenný prehľad: " + ", ".join(bits), "\n".join(parts)


def snapshot(cur, sent=None, cfg=CONFIG):
    """Only what next week's comparison needs, to keep the committed file small."""
    keep = ("id", "price_total", "price_exact")
    offers = primary_offers(cur, cfg)
    best = {t: {k: o.get(k) for k in keep} for t, o in watched_best(offers, cfg).items() if o}
    return {"generated_at": cur.get("generated_at"), "sent": sent,
            "offers": [{k: o.get(k) for k in keep} for o in offers], "watched": best}


def main(snap_path, cur_path, out_path, sent=None):
    cur = load(cur_path)
    promos = load(Path(cur_path).with_name("promos.json"))  # tab "🏷️ Akcie" (scraper/promos.py)
    title, body = digest(load(snap_path), cur, CONFIG["budget"], promos=promos, today=sent)
    Path(out_path).write_text(title + "\n" + body + "\n", encoding="utf-8")
    Path(snap_path).write_text(json.dumps(snapshot(cur, sent), separators=(",", ":")), encoding="utf-8")
    print(title)


if __name__ == "__main__":
    main(*sys.argv[1:5])
