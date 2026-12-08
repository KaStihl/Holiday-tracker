/* Tab "🏷️ Akcie" – vanilla JS, no dependencies.
 * Data: scraper/promos.py writes ./data/promos.json (embedded in dovolenka.html as #promos-data): the agencies'
 * current promotions read from their own promo pages once a day. The statistics of our own offers (discounts, first /
 * last minute, top discounts) come from app.js (window.DovolenkaApp) for the party selected on the page and are
 * re-rendered on its "dovolenka:update" event. Everything from the data is untrusted: DOM via textContent /
 * setAttribute only, links must be https://. */
(function () {
  "use strict";

  var STORE_KEY = "dovolenka.akcie.v1";
  var LM_DAYS = 21; // departure within this many days = last minute, whatever the label says
  var TOP_N = 5;    // per agency
  var BEST_PAGE = 6;
  var KINDS = {
    fm: { label: "First minute", cls: "kb-fm" },
    lm: { label: "Last minute", cls: "kb-lm" },
    kids: { label: "Deti zdarma", cls: "kb-kids" },
    other: { label: "Iné", cls: "kb-other" }
  };
  var SORTS = { deadline: "Podľa termínu", discount: "Podľa zľavy" };

  var params = new URLSearchParams(location.search);
  var isSample = params.get("sample") === "1";
  var D = null;        // promos.json
  var S = { k: [], sort: "deadline", by: "pct" };
  var started = false;
  var bestShown = BEST_PAGE;

  function $(id) { return document.getElementById(id); }
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }
  function clear(n) { while (n.firstChild) n.removeChild(n.firstChild); }
  function str(v) { return v === null || v === undefined ? "" : String(v); }
  function num(v) { var n = typeof v === "number" ? v : parseFloat(v); return isFinite(n) ? n : null; }
  function isDay(s) { return typeof s === "string" && /^\d{4}-\d{2}-\d{2}$/.test(s); }
  function safeUrl(u) {
    if (typeof u !== "string" || !/^https:\/\//i.test(u.trim())) return null;
    try { var p = new URL(u.trim()); return p.protocol === "https:" ? p.href : null; } catch (e) { return null; }
  }
  var nf = new Intl.NumberFormat("sk-SK", { maximumFractionDigits: 0 });
  function eur(v) { v = num(v); return v === null ? "—" : nf.format(Math.round(v)) + " €"; }
  function plural(n, one, few, many) { return n === 1 ? one : n >= 2 && n <= 4 ? few : many; }
  function dayMs(s) { var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(str(s)); return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) : null; }
  function todayIso() {
    var d = new Date();
    return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
  }
  function daysLeft(s) { var a = dayMs(s), b = dayMs(todayIso()); return a === null ? null : Math.round((a - b) / 86400000); }
  function fmtDay(s) { var t = dayMs(s); if (t === null) return ""; var d = new Date(t); return d.getUTCDate() + ". " + (d.getUTCMonth() + 1) + ". " + d.getUTCFullYear(); }
  function link(href, text, cls) {
    var u = safeUrl(href);
    if (!u) return el("span", cls || "", text);
    var a = el("a", cls || "", text);
    a.href = u; a.target = "_blank"; a.rel = "noopener noreferrer";
    return a;
  }
  function countdown(left) {
    if (left === 0) return "posledný deň";
    return "ešte " + left + " " + plural(left, "deň", "dni", "dní");
  }

  // ---------- data ----------
  function normPromo(p) {
    if (!p || typeof p !== "object" || typeof p.name !== "string" || !p.name.trim()) return null;
    var kinds = (Array.isArray(p.kinds) ? p.kinds : []).filter(function (k) { return KINDS[k]; });
    var dl = isDay(p.deadline) ? p.deadline : null;
    if (isSample && typeof p.deadline_in_days === "number") { // sample data: deadlines relative to today
      var t = dayMs(todayIso()) + p.deadline_in_days * 86400000;
      dl = new Date(t).toISOString().slice(0, 10);
    }
    if (dl && daysLeft(dl) < 0) return null; // expired since the last fetch
    return {
      name: p.name.trim().slice(0, 140), kinds: kinds.length ? kinds : ["other"],
      pct: num(p.max_pct), eur: num(p.max_eur), pagePct: num(p.page_max_pct), count: num(p.count), kidsOffers: num(p.kids_offers),
      deadline: dl, text: typeof p.text === "string" ? p.text.slice(0, 260) : "",
      conditions: (Array.isArray(p.conditions) ? p.conditions : []).filter(function (c) { return typeof c === "string" && c; }).slice(0, 6),
      url: safeUrl(p.url), link: p.from === "link"
    };
  }
  function agencies() {
    var list = D && Array.isArray(D.agencies) ? D.agencies : [];
    return list.filter(function (a) { return a && typeof a.id === "string" && typeof a.name === "string"; }).map(function (a) {
      return {
        id: a.id, name: a.name.slice(0, 60), home: safeUrl(a.home), status: str(a.status), note: str(a.note).slice(0, 200),
        stale: isDay(a.stale_since) ? a.stale_since : null,
        promos: (Array.isArray(a.promos) ? a.promos : []).map(normPromo).filter(Boolean)
      };
    });
  }

  // ---------- our offers (app.js) ----------
  function api() { return window.DovolenkaApp || null; }
  function isFM(o) { return /first\s*-?\s*minute|fr[üu]h\s*-?\s*bucher/i.test(str(o.discount_label)); }
  function isLM(o) {
    if (/last\s*-?\s*minute/i.test(str(o.discount_label))) return true;
    var d = daysLeft(o.date_from);
    return d !== null && d >= 0 && d <= LM_DAYS;
  }
  // a real discount: a lower price than the catalogue one or a promo label (not "Cena za os. × 3 (orientačne)")
  function hasDiscount(o) {
    return api().discPct(o) > 0 || /first|last|minute|zľav|zlav|rabatt|sleva|akci|%/i.test(str(o.discount_label).replace(/\(.*\)/, ""));
  }
  function discEur(o) { return o.price_original && o.price_original > o.price_total ? o.price_original - o.price_total : 0; }
  function offerStats() {
    var A = api(), by = {};
    if (!A) return by;
    A.offers().forEach(function (o) {
      var s = by[o.source] || (by[o.source] = { name: o.source_name, all: 0, disc: 0, fm: 0, lm: 0, maxPct: 0, maxEur: 0, list: [] });
      s.all++;
      var pct = A.discPct(o), e = discEur(o);
      if (hasDiscount(o)) { s.disc++; s.list.push(o); }
      if (isFM(o)) s.fm++;
      if (isLM(o)) s.lm++;
      if (pct > s.maxPct) s.maxPct = pct;
      if (e > s.maxEur) s.maxEur = e;
    });
    return by;
  }
  function offerKindOk(o) {
    if (!S.k.length) return true;
    return (S.k.indexOf("fm") >= 0 && isFM(o)) || (S.k.indexOf("lm") >= 0 && isLM(o));
  }
  function ranked(list) {
    var A = api();
    var key = S.by === "eur" ? discEur : function (o) { return A.discPct(o); };
    return list.filter(function (o) { return key(o) > 0; }).sort(function (a, b) { return key(b) - key(a) || a.price_total - b.price_total; });
  }

  // ---------- state ----------
  function loadState() {
    try {
      var s = JSON.parse(localStorage.getItem(STORE_KEY) || "null");
      if (s && typeof s === "object") {
        if (Array.isArray(s.k)) S.k = s.k.filter(function (k) { return KINDS[k]; });
        if (SORTS[s.sort]) S.sort = s.sort;
        if (s.by === "eur" || s.by === "pct") S.by = s.by;
      }
    } catch (e) { /* ignore */ }
  }
  function save() { try { localStorage.setItem(STORE_KEY, JSON.stringify(S)); } catch (e) { /* ignore */ } }

  // ---------- render ----------
  function kindBadge(k) { return el("span", "kb " + KINDS[k].cls, KINDS[k].label); }
  function promoOk(p) {
    if (!S.k.length) return true;
    return p.kinds.some(function (k) { return S.k.indexOf(k) >= 0; });
  }
  function promoMax(p) { return Math.max(p.pct || 0, p.pagePct || 0); }

  function renderControls(all) {
    var box = $("akcie-kinds");
    clear(box);
    var counts = {};
    all.forEach(function (a) { a.promos.forEach(function (p) { p.kinds.forEach(function (k) { counts[k] = (counts[k] || 0) + 1; }); }); });
    function chip(label, pressed, onClick, cnt) {
      var b = el("button", "chip" + (cnt === 0 ? " zero" : ""));
      b.type = "button";
      b.setAttribute("aria-pressed", pressed ? "true" : "false");
      b.appendChild(document.createTextNode(label));
      if (cnt !== undefined && cnt !== null) b.appendChild(el("span", "cnt", " " + cnt));
      b.addEventListener("click", onClick);
      return b;
    }
    box.appendChild(chip("Všetky", !S.k.length, function () { S.k = []; rerender(); }));
    Object.keys(KINDS).forEach(function (k) {
      box.appendChild(chip(KINDS[k].label, S.k.indexOf(k) >= 0, function () {
        var i = S.k.indexOf(k);
        if (i >= 0) S.k.splice(i, 1); else S.k.push(k);
        rerender();
      }, counts[k] || 0));
    });
    [].forEach.call(document.querySelectorAll("#akcie-sort [data-sort]"), function (b) {
      b.setAttribute("aria-pressed", b.getAttribute("data-sort") === S.sort ? "true" : "false");
    });
    [].forEach.call(document.querySelectorAll("#akcie-by [data-by]"), function (b) {
      b.setAttribute("aria-pressed", b.getAttribute("data-by") === S.by ? "true" : "false");
    });
  }

  function renderPromo(p) {
    var li = el("li", "pr" + (p.link ? " pr-link" : ""));
    var head = el("div", "pr-head");
    p.kinds.forEach(function (k) { if (k !== "other" || p.kinds.length === 1) head.appendChild(kindBadge(k)); });
    var mx = p.pct ? "až −" + p.pct + " %" : p.eur ? "až −" + eur(p.eur) : null;
    if (mx) head.appendChild(el("span", "pr-max", mx));
    li.appendChild(head);
    li.appendChild(link(p.url, p.name, "pr-name"));
    var meta = el("p", "pr-meta");
    if (p.deadline) {
      var left = daysLeft(p.deadline);
      meta.appendChild(el("span", "pr-dl" + (left <= 3 ? " urgent" : left <= 14 ? " soon" : ""), "platí do " + fmtDay(p.deadline)));
      meta.appendChild(el("span", "pr-left" + (left <= 3 ? " urgent" : ""), countdown(left)));
    } else if (!p.link) {
      meta.appendChild(el("span", "pr-dl muted", "termín neuvedený"));
    }
    var bits = [];
    if (p.count) bits.push(nf.format(p.count) + " " + plural(p.count, "ponuka", "ponuky", "ponúk") + " v akcii");
    if (p.pagePct && p.pagePct !== p.pct) bits.push("na 1. strane až −" + p.pagePct + " %");
    if (p.kidsOffers) bits.push(p.kidsOffers + "× dieťa zdarma na 1. strane");
    if (bits.length) meta.appendChild(el("span", "pr-stats", bits.join(" · ")));
    if (meta.firstChild) li.appendChild(meta);
    if (p.text && (p.link || !p.conditions.length)) li.appendChild(el("p", "pr-text", p.text));
    if (p.conditions.length) {
      var ul = el("ul", "pr-cond");
      p.conditions.slice(0, 4).forEach(function (c) { ul.appendChild(el("li", "", c)); });
      li.appendChild(ul);
      if (p.conditions.length > 4) {
        var more = el("details", "pr-more");
        var rest = p.conditions.length - 4;
        more.appendChild(el("summary", "", "+ " + rest + " " + plural(rest, "ďalšia podmienka", "ďalšie podmienky", "ďalších podmienok")));
        var ul2 = el("ul", "pr-cond");
        p.conditions.slice(4).forEach(function (c) { ul2.appendChild(el("li", "", c)); });
        more.appendChild(ul2);
        li.appendChild(more);
      }
    }
    return li;
  }

  function renderTop(stats) {
    var A = api(), wrap = el("div", "pa-top");
    var list = ranked(stats.list.filter(offerKindOk)).slice(0, TOP_N);
    if (!list.length) return null;
    wrap.appendChild(el("h4", "", "Najväčšie zľavy v našich ponukách (" + (S.by === "eur" ? "€" : "%") + ")"));
    var ol = el("ol", "pa-top-list");
    list.forEach(function (o) {
      var li = el("li", "");
      var pct = A.discPct(o), e = discEur(o);
      li.appendChild(el("span", "pt-disc mono", S.by === "eur" ? "−" + eur(A.pv(e, o)) : "−" + pct + " %"));
      var name = link(o.url, o.hotel, "pt-hotel");
      li.appendChild(name);
      li.appendChild(el("span", "pt-price mono", eur(A.pv(A.eff(o), o))));
      var sub = [o.country, o.date_from ? fmtDay(o.date_from) : "", o.nights ? o.nights + " " + plural(o.nights, "noc", "noci", "nocí") : ""]
        .filter(Boolean).join(" · ");
      li.appendChild(el("small", "pt-sub", sub + (S.by === "eur" ? " · −" + pct + " %" : e ? " · −" + eur(A.pv(e, o)) : "")));
      ol.appendChild(li);
    });
    wrap.appendChild(ol);
    return wrap;
  }

  function renderAgency(a, stats) {
    var card = el("article", "pa");
    card.setAttribute("data-agency", a.id);
    var head = el("div", "pa-head");
    head.appendChild(el("h3", "pa-name", a.name));
    if (a.status === "link") head.appendChild(el("span", "pa-badge", "len odkaz"));
    if (a.stale) head.appendChild(el("span", "pa-badge warn", "údaje z " + fmtDay(a.stale)));
    else if (a.status === "error") head.appendChild(el("span", "pa-badge warn", "stránka akcií nedostupná"));
    card.appendChild(head);
    if (stats && stats.all) {
      var line = el("p", "pa-stats");
      line.appendChild(el("strong", "", nf.format(stats.disc) + " " + plural(stats.disc, "ponuka", "ponuky", "ponúk") + " so zľavou"));
      line.appendChild(document.createTextNode(" z " + nf.format(stats.all) + " v trackeri"));
      if (stats.maxPct) line.appendChild(document.createTextNode(" · až −" + stats.maxPct + " %"));
      if (stats.fm) line.appendChild(document.createTextNode(" · first minute " + nf.format(stats.fm)));
      if (stats.lm) line.appendChild(document.createTextNode(" · last minute " + nf.format(stats.lm)));
      card.appendChild(line);
    }
    var promos = a.promos.filter(promoOk).slice();
    promos.sort(S.sort === "discount"
      ? function (x, y) { return promoMax(y) - promoMax(x) || (y.eur || 0) - (x.eur || 0); }
      : function (x, y) { return (x.deadline || "9999") < (y.deadline || "9999") ? -1 : (x.deadline || "9999") > (y.deadline || "9999") ? 1 : x.link - y.link; });
    if (promos.length) {
      var ul = el("ul", "pl");
      promos.forEach(function (p) { ul.appendChild(renderPromo(p)); });
      card.appendChild(ul);
    } else if (a.promos.length) {
      card.appendChild(el("p", "pa-none muted", "Žiadna akcia tohto typu."));
    } else {
      card.appendChild(el("p", "pa-none muted", a.status === "error" ? "Stránku akcií sa teraz nepodarilo načítať." : "Na stránke cestovky sme teraz nenašli žiadnu akciu."));
    }
    if (a.note && a.status === "link") card.appendChild(el("p", "pa-note muted", "Prečo len odkaz: " + a.note + "."));
    if (stats) { var top = renderTop(stats); if (top) card.appendChild(top); }
    var go = (a.promos[0] && a.promos[0].url) || a.home;
    if (go) {
      var foot = el("div", "pa-foot");
      foot.appendChild(link(go, "Pozrieť akcie na webe ↗", "btn btn-quiet btn-sm"));
      card.appendChild(foot);
    }
    return { node: card, a: a, promos: promos, stats: stats };
  }

  function agencyKey(r) {
    if (S.sort === "discount") {
      var m = 0;
      r.promos.forEach(function (p) { m = Math.max(m, promoMax(p)); });
      if (r.stats) m = Math.max(m, r.stats.maxPct || 0);
      return [-m, r.a.status === "link" ? 1 : 0];
    }
    var d = r.promos.map(function (p) { return p.deadline; }).filter(Boolean).sort()[0] || "9999-99-99";
    return [d, r.a.status === "link" ? 1 : 0];
  }

  function renderAgencies() {
    var all = agencies(), stats = offerStats();
    renderControls(all);
    var seen = {};
    all.forEach(function (a) { seen[a.id] = 1; });
    // sources with discounted offers but no promo entry still get a card with their statistics
    Object.keys(stats).forEach(function (id) {
      if (!seen[id] && stats[id].disc) all.push({ id: id, name: stats[id].name || id, home: null, status: "", note: "", stale: null, promos: [] });
    });
    var rows = all.map(function (a) { return renderAgency(a, stats[a.id]); })
      .filter(function (r) { return !S.k.length || r.promos.length; });
    rows.sort(function (x, y) {
      var a = agencyKey(x), b = agencyKey(y);
      return a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : a[1] - b[1] || x.a.name.localeCompare(y.a.name, "sk");
    });
    var box = $("akcie-list");
    clear(box);
    rows.forEach(function (r) { box.appendChild(r.node); });
    if (!rows.length) box.appendChild(el("p", "muted", D ? "Žiadna akcia tohto typu." : "Akcie zatiaľ nie sú stiahnuté."));
    var n = rows.reduce(function (s, r) { return s + r.promos.length; }, 0);
    $("akcie-count").textContent = n + " " + plural(n, "akcia", "akcie", "akcií") + " · " + rows.length + " " + plural(rows.length, "cestovka", "cestovky", "cestoviek");
  }

  function renderBest() {
    var A = api(), box = $("akcie-best");
    clear(box);
    if (!A) { box.appendChild(el("p", "muted", "Ponuky sa načítavajú…")); return; }
    var list = ranked(A.offers().filter(function (o) { return hasDiscount(o) && offerKindOk(o); }));
    var p = A.party();
    $("akcie-best-sub").textContent = "Z ponúk v trackeri" + (p.long ? " pre " + p.long : "") + " – " + (S.by === "eur" ? "najviac ušetríte v €" : "najvyššie percento zľavy") + ".";
    if (!list.length) { box.appendChild(el("p", "muted empty-note", "Teraz žiadna ponuka so zľavou" + (S.k.length ? " tohto typu" : "") + ".")); return; }
    var frag = document.createDocumentFragment();
    list.slice(0, bestShown).forEach(function (o) { frag.appendChild(A.card(o)); });
    box.appendChild(frag);
    if (list.length > bestShown) {
      var more = el("button", "btn-ghost more", "Zobraziť ďalšie (" + Math.min(list.length - bestShown, 12) + ")");
      more.type = "button";
      more.addEventListener("click", function () { bestShown += 12; renderBest(); });
      box.appendChild(more);
    }
  }

  function renderHead() {
    var sub = $("akcie-sub");
    var when = D && typeof D.fetched_at === "string" && !isNaN(Date.parse(D.fetched_at))
      ? new Intl.DateTimeFormat("sk-SK", { day: "numeric", month: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit" }).format(new Date(D.fetched_at))
      : null;
    sub.textContent = "Aktuálne first minute, last minute a ďalšie akcie priamo zo stránok cestoviek" +
      (when ? " (zisťované raz denne, naposledy " + when + ")" : "") +
      ". Pod každou cestovkou sú aj zľavy z našich stiahnutých ponúk pre zvolenú skupinu.";
  }

  function rerender() { save(); renderAgencies(); renderBest(); }

  function bind() {
    $("akcie-sort").addEventListener("click", function (e) {
      var b = e.target.closest("[data-sort]");
      if (b && SORTS[b.getAttribute("data-sort")]) { S.sort = b.getAttribute("data-sort"); rerender(); }
    });
    $("akcie-by").addEventListener("click", function (e) {
      var b = e.target.closest("[data-by]");
      if (b) { S.by = b.getAttribute("data-by") === "eur" ? "eur" : "pct"; bestShown = BEST_PAGE; rerender(); }
    });
    // party switch / filters in app.js changed the offers -> refresh the statistics (only while this tab is open)
    document.addEventListener("dovolenka:update", function () { if (started && !$("akcie-main").hidden) { renderAgencies(); renderBest(); } });
  }

  function start(json) {
    D = json && typeof json === "object" ? json : null;
    if (isSample) $("akcie-sample-note").hidden = false;
    loadState();
    bind();
    renderHead();
    renderAgencies();
    renderBest();
  }

  function init() {
    started = true;
    var inline = document.getElementById("promos-data");
    if (inline && !isSample) {
      var j = null;
      try { j = JSON.parse(inline.textContent); } catch (e) { j = null; }
      if (!j) { $("akcie-error").hidden = false; $("akcie-error").textContent = "Akcie cestoviek zatiaľ nie sú stiahnuté – pribudnú po najbližšom behu (Actions → Refresh)."; }
      start(j);
      return;
    }
    fetch(isSample ? "./data/promos.sample.json" : "./data/promos.json", { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(start)
      .catch(function (err) {
        $("akcie-error").hidden = false;
        $("akcie-error").textContent = "Nepodarilo sa načítať akcie cestoviek: " + (err && err.message ? err.message : "neznáma chyba");
        start(null);
      });
  }

  window.DovolenkaPromos = {
    show: function () {
      if (!started) init();
      else { renderAgencies(); renderBest(); } // the party may have changed while another tab was open
    }
  };
})();
