/* Page tabs "Zájazdy | Side – hotely pri pláži | 🏷️ Akcie" – vanilla JS, loaded after app.js, side.js and promos.js.
 * The selected tab is kept in the URL hash (#tab=side / #tab=akcie, next to app.js's filter keys, which ignore it),
 * remembered in localStorage, and ?tab=side still works (old links). Each panel is a <main>; a tab's code is asked
 * for its data only on its first opening (window.DovolenkaSide.show / window.DovolenkaPromos.show). */
(function () {
  "use strict";

  var KEY = "dovolenka.tab";
  var TABS = ["offers", "side", "akcie"];
  var PANEL = { offers: "main", side: "side-main", akcie: "akcie-main" };
  var BTN = { offers: "tab-offers", side: "tab-side", akcie: "tab-akcie" };
  var current = null;

  function $(id) { return document.getElementById(id); }
  function hashTab() {
    var t = new URLSearchParams(location.hash.replace(/^#/, "")).get("tab");
    return TABS.indexOf(t) >= 0 ? t : null;
  }
  function writeHash(tab) {
    var h = new URLSearchParams(location.hash.replace(/^#/, ""));
    if (tab === "offers") h.delete("tab"); else h.set("tab", tab);
    var s = h.toString();
    try { history.replaceState(null, "", location.pathname + location.search + (s ? "#" + s : "")); } catch (e) { /* ignore */ }
  }

  function setTab(tab, focus, keepHash) {
    if (TABS.indexOf(tab) < 0 || !$(PANEL[tab])) tab = "offers";
    current = tab;
    TABS.forEach(function (t) {
      var p = $(PANEL[t]), b = $(BTN[t]);
      if (p) p.hidden = t !== tab;
      if (b) {
        b.setAttribute("aria-selected", t === tab ? "true" : "false");
        b.tabIndex = t === tab ? 0 : -1;
      }
    });
    document.body.setAttribute("data-tab", tab);
    var oh = $("offers-head");
    if (oh) oh.hidden = tab === "side"; // the 👥 party switch stays on the Akcie tab (its statistics use it)
    ["deeplinks-block", "sources-block"].forEach(function (id) { var n = $(id); if (n && n.parentNode !== $("main")) n.hidden = tab !== "offers"; });
    try { localStorage.setItem(KEY, tab); } catch (e) { /* ignore */ }
    if (!keepHash) writeHash(tab);
    if (focus) $(BTN[tab]).focus();
    if (tab === "side" && window.DovolenkaSide) window.DovolenkaSide.show();
    if (tab === "akcie" && window.DovolenkaPromos) window.DovolenkaPromos.show();
  }

  function init() {
    TABS.forEach(function (t) {
      var b = $(BTN[t]);
      if (b) b.addEventListener("click", function () { setTab(t); });
    });
    $("tabs").addEventListener("keydown", function (e) {
      if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
      e.preventDefault();
      var avail = TABS.filter(function (t) { return $(BTN[t]); });
      var i = avail.indexOf(current) + (e.key === "ArrowRight" ? 1 : -1);
      setTab(avail[(i + avail.length) % avail.length], true);
    });
    window.addEventListener("hashchange", function () {
      var t = hashTab() || "offers";
      if (t !== current) setTab(t, false, true);
    });
    var t = hashTab(), fromHash = !!t;
    if (!t) {
      var q = new URLSearchParams(location.search).get("tab");
      t = TABS.indexOf(q) >= 0 ? q : null;
    }
    if (!t) { try { t = localStorage.getItem(KEY); } catch (e) { t = null; } }
    t = TABS.indexOf(t) >= 0 ? t : "offers";
    setTab(t, false, fromHash || t === "offers");
  }

  init();
})();
