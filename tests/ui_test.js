/* UI test of the offers page (Playwright, Chromium; no other dependency).
 *   node tests/ui_test.js [screenshot dir]
 * Pages: file:// dovolenka.html (real data) and site/index.html?sample=1 (served locally), at 390 and 1280 px, light
 * and dark. Checks: no console errors, no horizontal overflow, pin/unpin persists across reload, a gone pin shows its
 * snapshot, the party stepper changes prices and labels estimates, gallery arrows/keyboard, the Akcie tab. External requests are
 * answered locally (photos -> generated SVG), so the test runs offline. */
"use strict";
const { chromium } = require("playwright");
const http = require("http");
const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "..");
const OUT = process.argv[2] || path.join(ROOT, "tests", "shots");
fs.mkdirSync(OUT, { recursive: true });

function svg(url) {
  let h = 0;
  for (const c of url) h = (h * 31 + c.charCodeAt(0)) % 360;
  return `<svg xmlns="http://www.w3.org/2000/svg" width="800" height="450" viewBox="0 0 800 450">
<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="hsl(${h},70%,72%)"/>
<stop offset=".62" stop-color="hsl(${(h + 30) % 360},65%,58%)"/><stop offset=".62" stop-color="hsl(195,70%,45%)"/>
<stop offset="1" stop-color="hsl(200,75%,32%)"/></linearGradient></defs><rect width="800" height="450" fill="url(#g)"/>
<circle cx="${120 + (h * 7) % 560}" cy="110" r="46" fill="hsl(45,100%,85%)" opacity=".9"/>
<rect x="${80 + (h * 3) % 400}" y="150" width="260" height="130" rx="6" fill="#fff" opacity=".85"/>
<g fill="hsl(${h},40%,35%)" opacity=".7">${[0, 1, 2, 3].map((i) => `<rect x="${100 + (h * 3) % 400 + i * 60}" y="175" width="34" height="34" rx="3"/>`).join("")}</g>
<rect y="380" width="800" height="70" fill="hsl(40,60%,80%)"/></svg>`;
}

function serve() {
  const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json" };
  const srv = http.createServer((req, res) => {
    const u = new URL(req.url, "http://x");
    const f = path.join(ROOT, "site", decodeURIComponent(u.pathname === "/" ? "/index.html" : u.pathname));
    if (!f.startsWith(path.join(ROOT, "site")) || !fs.existsSync(f)) { res.writeHead(404); res.end(); return; }
    res.writeHead(200, { "Content-Type": types[path.extname(f)] || "application/octet-stream" });
    fs.createReadStream(f).pipe(res);
  });
  return new Promise((r) => srv.listen(0, "127.0.0.1", () => r(srv)));
}

let failures = 0;
function check(cond, msg) {
  if (!cond) { failures++; console.log("  FAIL " + msg); } else console.log("  ok   " + msg);
}

async function newPage(browser, width, scheme) {
  const ctx = await browser.newContext({ viewport: { width, height: width < 500 ? 844 : 900 }, colorScheme: scheme,
    deviceScaleFactor: 1, hasTouch: width < 500 });
  await ctx.route(/^https?:\/\/(?!127\.0\.0\.1)/, (route) => {
    const r = route.request();
    if (r.resourceType() === "image") return route.fulfill({ status: 200, contentType: "image/svg+xml", body: svg(r.url()) });
    if (r.url().includes("version.json")) return route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
    if (r.resourceType() === "stylesheet") return route.fulfill({ status: 200, contentType: "text/css", body: "" });
    return route.fulfill({ status: 204, body: "" });
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
  return { ctx, page, errors };
}

async function noOverflow(page) {
  return page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
}
async function firstPrices(page, n) {
  return page.$$eval("#offers .offer .price-total", (els, n) => els.slice(0, n).map((e) => e.textContent), n);
}

async function run(browser, name, url, width, scheme, deep) {
  console.log(`${name} ${width}px ${scheme}`);
  const { ctx, page, errors } = await newPage(browser, width, scheme);
  await page.goto(url);
  await page.waitForSelector("#offers .offer", { timeout: 30000 });
  await page.waitForTimeout(300);
  check(await noOverflow(page), "no horizontal overflow");
  const tag = `${name}-${width}-${scheme}`;
  await page.screenshot({ path: path.join(OUT, `${tag}-top.png`) });
  await page.evaluate(() => document.getElementById("ponuky").scrollIntoView());
  await page.waitForTimeout(250);
  await page.screenshot({ path: path.join(OUT, `${tag}-offers.png`) });
  const cols = await page.evaluate(() => getComputedStyle(document.getElementById("offers")).gridTemplateColumns.split(" ").length);
  check(width < 500 ? cols === 1 : cols >= 2 && cols <= 3, `offer grid has ${cols} column(s)`);

  if (deep) {
    // gallery: arrows + keyboard
    const gal = await page.$("#offers .offer .gal-next");
    if (gal) {
      const card = await gal.evaluateHandle((b) => b.closest(".offer-media"));
      const count = await card.$(".gal-count");
      const before = await count.textContent();
      await card.hover();
      await gal.click();
      await page.waitForTimeout(700);
      const after = await count.textContent();
      check(before.startsWith("1 /") && after.startsWith("2 /"), `gallery arrow: ${before} -> ${after}`);
      const track = await card.$(".gal-track");
      await track.focus();
      await page.keyboard.press("ArrowRight");
      await page.waitForTimeout(700);
      check((await count.textContent()).startsWith("3 /") || (await count.textContent()).startsWith("1 /"), "gallery keyboard ArrowRight");
      const imgs = await card.$$eval("img", (l) => l.filter((i) => i.getAttribute("src")).length);
      check(imgs >= 2, `gallery images loaded on demand (${imgs})`);
    } else check(name !== "sample", "a card with a photo gallery" + (name !== "sample" ? " (none in this data – skipped)" : ""));

    // pin + reload
    const firstHotel = await page.$eval("#offers .offer .offer-hotel", (e) => e.textContent);
    await page.click("#offers .offer .pin-btn");
    check(await page.$eval("#offers .offer .pin-btn", (b) => b.getAttribute("aria-pressed")) === "true", "pin button pressed");
    check((await page.$$("#pins-list .offer")).length === 1, "pinned card in 📌 Pripnuté");
    await page.reload();
    await page.waitForSelector("#offers .offer");
    const pinned = await page.$$eval("#pins-list .offer .offer-hotel", (l) => l.map((e) => e.textContent));
    check(pinned.length === 1 && pinned[0] === firstHotel, "pin persists across reload: " + pinned.join(", "));
    check(/od pripnutia/.test(await page.$eval("#pins-list .offer .price-pin", (e) => e.textContent)), "price change since pinning shown");
    await page.evaluate(() => document.getElementById("pins-block").scrollIntoView());
    await page.screenshot({ path: path.join(OUT, `${tag}-pins.png`) });
    // a pin of an offer that left the data
    await page.evaluate(() => {
      const k = "dovolenka.pins.v1";
      const l = JSON.parse(localStorage.getItem(k));
      l.push({ id: "satur:000000000000", party: "a1-c10-12", hotel: "Zmiznutý hotel", place: "Side, Turecko", country_code: "TR",
        date_from: "2027-07-10", nights: 7, board: "AI", price: 2222, url: "https://example.com/x", source: "satur",
        source_name: "Satur", at: "2026-11-20" });
      localStorage.setItem(k, JSON.stringify(l));
    });
    await page.reload();
    await page.waitForSelector("#pins-list .offer.gone");
    check(/už nie je v ponuke – naposledy 2\s222 €/.test(await page.$eval("#pins-list .gone", (e) => e.textContent)), "gone pin shows last price");
    await page.evaluate(() => document.getElementById("pins-block").scrollIntoView());
    await page.screenshot({ path: path.join(OUT, `${tag}-pins-gone.png`) });
    // export / import
    await page.click("#pins-io-btn");
    const exported = await page.$eval("#pins-export", (t) => t.value);
    check(JSON.parse(exported).pins.length === 2, "export has both pins");
    await page.click("#pins-list .gone .pin-btn"); // remove the gone one
    await page.click("#pins-list .offer .pin-btn"); // unpin the other
    check((await page.$$("#pins-list .offer")).length === 0, "unpinned");
    await page.fill("#pins-import", exported);
    await page.click("#pins-import-btn");
    check((await page.$$("#pins-list .offer")).length === 2, "import restores pins: " + (await page.textContent("#pins-io-msg")));
    await page.click("#pins-list .offer:not(.gone) .pin-btn");
    await page.click("#pins-list .gone .pin-btn");
    await page.reload();
    await page.waitForSelector("#offers .offer");
    check((await page.$$("#pins-list .offer")).length === 0, "unpin persists across reload");

    // party stepper: 1+2 -> 2+2 (scraped) -> 3+2 (estimated) -> + child
    const p0 = await firstPrices(page, 3);
    await page.click('#party-editor [data-key="a+"]');
    await page.waitForTimeout(100);
    check(/osoby=a2-c10-12/.test(page.url()) || (await page.evaluate(() => location.hash)).includes("a2-c10-12"), "hash osoby=a2-c10-12");
    check((await page.$$("#offers .offer.est")).length === 0, "2+2 is a scraped party (no estimates)");
    await page.click('#party-editor [data-key="a+"]');
    await page.waitForTimeout(100);
    const est = await page.$$("#offers .offer.est");
    const n = await page.$$("#offers .offer");
    check(est.length > 0 && est.length === n.length, `3+2: every card estimated (${est.length}/${n.length})`);
    const note = await page.$eval("#offers .offer .price-note", (e) => e.textContent);
    check(/≈ odhad pre 5 os\. \(prepočet z „/.test(note), "estimate label: " + note);
    check(!(await page.$eval("#party-fetch", (e) => e.hidden)), "'Stiahnuť presné ceny' shown");
    await page.click("#party-fetch-btn");
    check((await page.textContent("#pf-adults")) === "3" && (await page.textContent("#pf-ages")) === "10,12", "dispatch values 3 / 10,12");
    await page.click('#party-editor [data-key="add"]');
    await page.waitForTimeout(100);
    const p3 = await firstPrices(page, 3);
    check(p3.join() !== p0.join(), `prices changed ${p0.join(" | ")} -> ${p3.join(" | ")}`);
    check((await page.evaluate(() => location.hash)).includes("osoby=a3-c10-12-12"), "hash osoby=a3-c10-12-12 (new child gets the last age)");
    await page.evaluate(() => document.getElementById("party-block").scrollIntoView());
    await page.screenshot({ path: path.join(OUT, `${tag}-party-est.png`) });
    await page.reload();
    await page.waitForSelector("#offers .offer");
    check((await page.$$("#offers .offer.est")).length > 0 && (await page.$eval(".step-val", (e) => e.textContent)) === "3",
      "custom party persists across reload");
    check(await noOverflow(page), "no horizontal overflow (custom party)");
    await page.evaluate(() => document.getElementById("watch-block").scrollIntoView());
    await page.screenshot({ path: path.join(OUT, `${tag}-watch.png`) });
    // back to the default via preset
    await page.click('#party-editor [data-key^="pre:"]');
    check((await page.$$("#offers .offer.est")).length === 0, "preset back to the default party");
    // the Side tab still works
    await page.click("#tab-side");
    const sideShown = await page.$eval("#side-main", (e) => e.hidden === false);
    check(sideShown, "Side tab opens");
    check(await noOverflow(page), "no horizontal overflow (Side tab)");
    await page.click("#tab-offers");
  }
  await akcie(page, tag, name, deep);
  check(errors.length === 0, "no console errors" + (errors.length ? ": " + errors.slice(0, 3).join(" | ") : ""));
  await ctx.close();
}

// tab "🏷️ Akcie": agency cards, filter chips, sort, biggest discounts as offer cards, tab kept in the URL hash
async function akcie(page, tag, name, deep) {
  await page.click("#tab-akcie");
  await page.waitForSelector("#akcie-list .pa", { timeout: 15000 });
  await page.waitForTimeout(200);
  check(await page.$eval("#akcie-main", (e) => !e.hidden) && await page.$eval("#main", (e) => e.hidden), "Akcie tab opens");
  check((await page.evaluate(() => location.hash)).includes("tab=akcie"), "hash has tab=akcie");
  check(await noOverflow(page), "no horizontal overflow (Akcie tab)");
  const n = (await page.$$("#akcie-list .pa")).length;
  check(n >= 3, `agency cards: ${n}`);
  const links = await page.$$eval("#akcie-main a[href]", (l) => l.map((a) => a.getAttribute("href")));
  check(links.length > 0 && links.every((h) => h.startsWith("https://")), `all ${links.length} links https`);
  const best = (await page.$$("#akcie-best .offer")).length;
  check(best > 0, `biggest discounts as offer cards: ${best}`);
  check((await page.$$("#akcie-list .pr-left")).length > 0, "deadline countdown shown");
  await page.screenshot({ path: path.join(OUT, `${tag}-akcie.png`) });
  await page.evaluate(() => document.getElementById("h-akcie-best").scrollIntoView());
  await page.waitForTimeout(150);
  await page.screenshot({ path: path.join(OUT, `${tag}-akcie-best.png`) });
  if (deep) {
    // filter: First minute only -> every promo shown carries the badge
    const fmChip = await page.$('#akcie-kinds .chip:has-text("First minute")');
    await fmChip.click();
    const kinds = await page.$$eval("#akcie-list .pr", (l) => l.map((li) => !!li.querySelector(".kb-fm")));
    check(kinds.length > 0 && kinds.every(Boolean), `First minute filter (${kinds.length} promos)`);
    await page.click('#akcie-kinds .chip:has-text("First minute")');
    // sort by discount, biggest discounts by €
    await page.click('#akcie-sort [data-sort="discount"]');
    check(await page.$eval('#akcie-sort [data-sort="discount"]', (b) => b.getAttribute("aria-pressed")) === "true", "sort by discount");
    await page.click('#akcie-by [data-by="eur"]');
    check(await page.$eval('#akcie-by [data-by="eur"]', (b) => b.getAttribute("aria-pressed")) === "true", "biggest discounts by €");
    await page.evaluate(() => document.getElementById("h-akcie-list").scrollIntoView());
    await page.screenshot({ path: path.join(OUT, `${tag}-akcie-sorted.png`) });
    await page.click('#akcie-sort [data-sort="deadline"]');
    await page.click('#akcie-by [data-by="pct"]');
    // the tab survives a reload (hash) and pinning from the Akcie tab works
    await page.reload();
    await page.waitForSelector("#akcie-list .pa");
    check(await page.$eval("#akcie-main", (e) => !e.hidden), "Akcie tab persists across reload");
    await page.waitForSelector("#akcie-best .offer .pin-btn");
    await page.click("#akcie-best .offer .pin-btn");
    check(await page.$eval("#akcie-best .offer .pin-btn", (b) => b.getAttribute("aria-pressed")) === "true", "pin from the Akcie tab");
    await page.click("#akcie-best .offer .pin-btn");
  }
  await page.click("#tab-offers");
  check(!(await page.evaluate(() => location.hash)).includes("tab="), "hash without tab on Zájazdy");
}

(async () => {
  const srv = await serve();
  const base = `http://127.0.0.1:${srv.address().port}`;
  const browser = await chromium.launch();
  try {
    for (const width of [390, 1280]) {
      for (const scheme of ["light", "dark"]) {
        await run(browser, "real", "file://" + path.join(ROOT, "dovolenka.html"), width, scheme, scheme === "light");
        await run(browser, "sample", base + "/index.html?sample=1", width, scheme, true);
      }
    }
  } finally {
    await browser.close();
    srv.close();
  }
  console.log(failures ? `${failures} FAILED` : "all passed");
  process.exit(failures ? 1 : 0);
})();
