# Holiday tracker (Dovolenka tracker)

Flight-tracker štýl sledovania first minute / last minute dovoleniek. Čo sa hľadá (osoby, vek detí, termín,
počet nocí, budget, strop ceny, letiská, auto/psy, strava, destinácie vrátane exotiky) je v
[`nastavenia.yml`](nastavenia.yml) – predvolene leto 2027 (júl–august), 1 dospelý + 2 deti (10 a 12 r.),
7–14 nocí, letecky z Bratislavy/Viedne alebo autom so 2 psami, budget ~3 000 €, strop 6 000 €, All Inclusive,
Európa + Egypt/Tunisko/Maroko + vzdialené destinácie (SAE, Omán, Maldivy, Thajsko, Mexiko, Dominikánska rep., …).

## Zmena nastavení (aj z mobilu)
1. Na github.com otvorte [`nastavenia.yml`](nastavenia.yml) → ceruzka ✏️ (Edit).
2. Zmeňte hodnoty (vysvetlivky sú priamo v súbore) → **Commit changes** do vetvy `main`.
3. Push spustí workflow **Refresh** (Actions) – o ~10–15 minút je nový `dovolenka.html`.
   Chybná hodnota (napr. zlý dátum) = červený beh s popisom chyby v kroku „Unit tests“/„Scrape“.
   Ručne sa dá beh spustiť aj cez Actions → Refresh → Run workflow (`workflow_dispatch`).

**Výsledok:** [`dovolenka.html`](dovolenka.html) – jeden súbor so všetkými dátami. Stiahnite ho
(*Download raw file*) a otvorte dvojklikom v prehliadači, funguje aj offline. Obnovuje sa 2× denne.

## Ako to funguje
- `scraper/` – Python (requests + BeautifulSoup). Každá cestovka má adaptér v `scraper/adapters/`.
  Kritériá sú v `nastavenia.yml` (načíta a overí ich `scraper/config.py`). `run.py` filtruje, skóruje, deduplikuje a drží históriu cien.
- `site/` – zdroj stránky (HTML/CSS/JS). `scraper/build_html.py` z neho a z `site/data/offers.json`
  poskladá samostatný `dovolenka.html`.
- `.github/workflows/refresh.yml` – 2× denne (04:17 a 16:17 UTC): testy → scraping → commit dát →
  `dovolenka.html` → commit → e-mail s digestom.

## Zdroje
| Cestovka | Režim |
|---|---|
| Satur.sk | sťahované ponuky (letecky z BTS, autom vrátane „so psom“) |
| Čedok.sk | sťahované ponuky (letecky z BTS a VIE) |
| TIP travel | sťahované, keď zverejnia leto 2027 |
| Kartago Tours, Fischer | sťahované ponuky (JSON vyhľadávania, letecky z BTS a VIE, **presné ceny pre 1 dospelého + 2 deti**) |
| _Vzdialené destinácie_ | Kartago/Fischer: krajiny z `nastavenia.yml`, ktoré sú v predaji (ID destinácií z ich API); Čedok a Satur: 1 stránka na krajinu (najlacnejšie termíny) |
| Exim Tours | len odkaz – eximtours.sk presmerúva na kartago.sk (ponuky prichádzajú cez Kartago) |
| Invia, Blue Style, Seneca, Koala, Firo | len odkazy (zákaz sťahovania / robots.txt / JavaScript) |

Ceny zo Satur, Čedok a TIP sú **orientačné** (cena za osobu pri 2 dospelých × počet osôb z nastavení; v dátach
`price_note`) – vždy overte u cestovky. Kartago a Fischer počítajú cenu priamo pre zostavu z `nastavenia.yml`
(dospelí + deti s vekom), sú teda presné. Výnimka: pri ~30 najlepších ponukách Čedoku s preferovanou stravou tracker
zisťuje z detailu ponuky **presnú cenu pre nastavenú zostavu** (v e-maile ✓, v dátach `price_exact: true` a pôvodný
odhad v `price_approx`). Každá ponuka má aj `continent` (Európa, Afrika, Blízky východ, Ázia, Indický oceán,
Karibik a Amerika).

## Skupiny osôb (👥 Osoby)
`skupiny` v `nastavenia.yml` = najviac 4 skupiny `{nazov, adults, children_ages}` (bez `skupiny` platí staré
`adults` + `children_ages` ako jediná skupina). Na stránke sa medzi nimi prepína tlačidlami **👥 Osoby** (hore aj vo
filtroch; výber sa pamätá a je v odkaze `#osoby=<id>`). Každá ponuka má `party` (id zloženia, napr. `a1-c10-12`,
`a2-c10-12`, `a2`); `criteria.parties` a `criteria.default_party` ich popisujú.
- **Prvá (hlavná) skupina** sa sťahuje ako doteraz a jej ponuky majú pôvodné `id` (história cien pokračuje).
- **Ďalšie skupiny:** Kartago/Fischer a Ruefa sa pýtajú zvlášť, ale úsporne – len najlepšie destinácie z behu hlavnej
  skupiny (Kartago/Fischer ≤ 8, Ruefa ≤ 5 požiadaviek na skupinu, Ruefa aj sledované hotely), Čedok zistí presnú cenu
  pre ~6 najlepších ponúk; orientačné ceny (Satur, Čedok, BILLA Reisen, …) sa bez ďalších požiadaviek prepočítajú
  (cena za osobu × počet osôb skupiny). Id ponuky je `<id>@<skupina>` – vlastná história cien.
- V `offers.json` majú ponuky ďalších skupín len polia, ktoré sa líšia od ponuky hlavnej skupiny (`base`); ak by súbor
  presiahol ~8 MB, ďalšie skupiny si nechajú len najlepšie ponuky (`party_cap`).
- Týždenný e-mail je len pre hlavnú skupinu.
- **Ľubovoľný počet osôb na stránke:** v paneli „Počet osôb“ sa dá nastaviť 1–6 dospelých a deti s vekom 0–17
  (spolu najviac 8). Ak zloženie zodpovedá stiahnutej skupine, použijú sa jej ceny; inak sa ceny **odhadnú** z najbližšej
  stiahnutej skupiny (cena za osobu × počet osôb; ak majú dve skupiny s rovnakými deťmi presnú cenu toho istého termínu,
  cena ďalšieho dospelého sa vezme z ich rozdielu). Takéto ceny sú označené „≈ odhad pre X os. (prepočet z …)“ a
  počítajú sa z nich KPI, triedenie aj filtre. Výber sa pamätá a je v odkaze (`#osoby=a3-c8-10-12`).
- **Skupina na požiadanie (presné ceny bez úpravy nastavení):** Actions → Refresh → Run workflow, vyplniť `dospeli`
  (1–6) a `deti_vek` (napr. `10,12` alebo `8,10,12`; prázdne = bez detí). Beh ju overí, uloží do
  `site/data/extra_parties.json` a 7 dní ju sťahuje každý beh ako ďalšiu skupinu (rovnaké obmedzené počty požiadaviek),
  na stránke ako napr. „2+3 (8,10,12) – na požiadanie“. Naraz najviac 2 (novšia vytlačí staršiu); plánované behy
  nič nepridávajú, len ich nechajú dobehnúť. Chybné zadanie = červený beh s popisom.

## Fotky, karty ponúk a 📌 Pripnuté
- Karta ponuky: veľká fotka hore (16:9, načítava sa až pri zobrazení), pri viacerých fotkách galéria (potiahnutie
  prstom, šípky ‹ ›, na klávesnici šípky vľavo/vpravo), pod ňou hotel, termín, strava a cenový blok.
- Fotky: adaptéry berú to, čo už majú v stiahnutých dátach (Kartago/Fischer `hotel.images` z API, Čedok/Itaka galéria
  v JSON stránky, BILLA/Satur obrázky na kartách, Hydrotour `obrazokUrl` + prípadné zoznamy fotiek) – žiadne ďalšie
  požiadavky. V `offers.json` sú raz na hotel v `photos` (`{kľúč hotela: [url, …]}`, najviac 5, len https; ďalšie URL
  relatívne k prvej) a ponuka má `image` len vtedy, keď sa líši od prvej fotky hotela (`scraper/common.py` `pack_photos`).
  Veľkosť mapy sa započíta do limitu ~8 MB (`fit_size`).
- **📌 Pripnúť** na každej karte (aj v ⭐ Sledovaných): pripnuté ponuky sú hore v sekcii 📌 Pripnuté s aktuálnou cenou,
  overením a zmenou ceny od pripnutia. Ukladajú sa v prehliadači (localStorage `dovolenka.pins.v1`) ako záznam s cenou
  v čase pripnutia, takže ponuka, ktorá z dát zmizne, sa ukáže ako „už nie je v ponuke – naposledy X €“. Prenos medzi
  telefónom a PC: „Preniesť (export / import)“ – skopírovať text a vložiť ho na druhom zariadení.

## Sledované hotely
`sledovane_hotely` v `nastavenia.yml` = zoznam názvov (stačí časť, bez ohľadu na diakritiku/veľkosť písmen; slová
hotel/resort/spa/& sa ignorujú – `scraper/watch.py`). Zhodné ponuky dostanú v dátach `watched: "<názov>"`, zostávajú aj
nad `price_cap` (do 2× stropu, `over_cap: true`, na stránke „nad strop“) a v akejkoľvek strave. Na stránke sú hore
v sekcii ⭐ Sledované hotely (najlacnejšia ponuka každého hotela v každej cestovke, alebo „zatiaľ bez ponuky“ s odkazmi),
filter „⭐ Len sledované hotely“ a ⭐ na kartách; týždenný e-mail ich má ako prvú sekciu so zmenou ceny od minulého.

Cielené dohľadanie (`watch(cfg, terms, hints)` v adaptéroch, ≤ 10 požiadaviek na cestovku a beh, robots.txt platí):
žiadna z cestoviek nemá názvové vyhľadávanie, ktoré robots.txt povoľuje (Satur `/ajax`, Čedok `/api` sú zakázané,
Kartago/Fischer API názov ignoruje). Preto sa číta celá ponuka **miesta/krajiny, kde bol hotel už videný**
(tento alebo minulý beh, ktorákoľvek cestovka): Satur – zoznam miesta `/dovolenka/<krajina>/<miesto>` (napr. Side,
Evrenseki), Čedok – všetky strany krajiny, Kartago/Fischer – všetky hotely krajiny bez filtra stravy. Hotel, ktorý ešte
nikde nebol videný, sa ukáže, keď sa objaví v bežne sťahovaných zoznamoch.

## 🏨 Side – hotely pri pláži (druhá záložka)
Hore na stránke prepínač **Zájazdy | Side – hotely pri pláži** (pamätá sa; `?tab=side` otvorí rovno Side). Nastavenia:
`side_hotely` v `nastavenia.yml` (oblasti, max. vzdialenosť od pláže, kritériá, odhad transferu). Kód: `scraper/side.py`
(po `run.py`), `side_hotels.py` (OSM), `flights.py` (letenky), `hotel_only.py` (len ubytovanie); stránka `site/side.js`.
- **Hotely a vzdialenosť od pláže:** OpenStreetMap cez Overpass API – 1 dotaz najviac raz týždenne, cache
  `site/data/side_hotels.json`. Hlavná inštancia overpass-api.de má v robots.txt `Disallow: /api/`, preto sa používa
  verejná inštancia overpass.kumi.systems (záloha overpass.private.coffee; obe bez robots.txt).
- **Rodinné kritériá** (rodinná izba, aquapark, detský klub/animácie, All Inclusive) s uvedeným zdrojom: popis/ikony
  hotela v API Kartago/Fischer (aj GPS a „Vzdialenosť k pláži“), ikony na kartách Satur a BILLA, názvy izieb, filtre Ruefa
  (Wasserrutsche, Familienzimmer, Direkte Strandlage), OSM (vodný park/tobogan v areáli). „?“ = neznáme, nie „nie“.
- **Ceny zájazdov** z `offers.json` (všetky skupiny), priradené k hotelom podľa názvu (alebo GPS z Kartago/Fischer).
- **Letenky** VIE/BTS/BRQ → AYT: Travelpayouts Data API (`TRAVELPAYOUTS_TOKEN` v Actions secrets), cache Aviasales,
  cena za 1 os. × počet osôb – orientačne; spiatočné aj 2× jednosmerné. Bez tokenu sa ukáže návod.
- **Len ubytovanie:** zatiaľ žiadny legitímny zdroj (overené 6. 11. 2026): Hotellook (Travelpayouts) už neexistuje (404),
  Kartago/Fischer/Ruefa predávajú Turecko len s letenkou, zoznam BILLA „Nur Hotel“ sa načítava JavaScriptom
  (`hotel_only.py`, `BILLA_ENABLED = False`). Stránka preto píše „cena len ubytovania nedostupná“ a vlastný balík je
  letenky + transfer + „ubytovanie ?“ – cenu hotela si overíte tlačidlom „Overiť na Booking.com“. Ruefa filtre
  a prípadné ďalšie zdroje sa obnovujú najviac raz denne (cache `site/data/side_daily.json`).
- **Vlastný balík** = letenky + ubytovanie + 2 × `transfer_eur` vedľa najlacnejšieho zájazdu toho hotela (rozdiel v €).
- **Booking.com** sa nesťahuje (podmienky) – len odkaz „Overiť na Booking.com“ s menom hotela, termínom a osobami.

## 🏷️ Akcie (tretia záložka)
Hore prepínač **Zájazdy | Side – hotely pri pláži | 🏷️ Akcie** (záložka je v odkaze ako `#tab=akcie` / `#tab=side`
a pamätá sa). Kód: `scraper/promos.py` (po `side.py`) → `site/data/promos.json`, stránka `site/promos.js`, prepínanie
záložiek `site/tabs.js`.
- **Akcie cestoviek** – názov, typ (First minute / Last minute / Deti zdarma / iné), najvyššia zľava (% alebo €), platnosť
  („platí do 15. 12. 2026 · ešte 7 dní“), hlavné podmienky (záloha, deti zdarma, storno, garancia ceny) a odkaz. Číta sa
  zo stránok akcií cestoviek **najviac raz denne** (cache `promos.json` s `fetched_at`/`day`; ďalší beh v ten istý deň
  nič nesťahuje, `DOVOLENKA_PROMOS_FORCE=1` vynúti) a najviac 5 stránok na cestovku; robots.txt platí (`common.get`).
  Cestovka, ktorej stránka zlyhá, si nechá včerajšie akcie (najviac 7 dní, „údaje z …“).

  | Cestovka | Odkiaľ (overené 8. 12. 2026) |
  |---|---|
  | Satur | dlaždice akcií na úvodnej stránke + `/first-minute` (podmienky, karty) + `/last-minute` |
  | Čedok | `/first-minute/`, `/last-minute/` (JSON stránky: počet ponúk, zľavy) + kampaň z karuselu úvodnej stránky (napr. Zľava v appke) |
  | Kartago, Fischer | `/first-minute` (výhody, termín z „Často kladených otázok“); last minute len odkaz (obsah cez JavaScript) |
  | BILLA Reisen | `/Specials.html` (Aktionen) + `/Specials/Fruehbucher.html` |
  | Ruefa | `/urlaub/fruehbucher`; Last Minute len odkaz |
  | Itaka | `/last-minute/` (JSON stránky) |
  | TIP travel, Koala, Hydrotour | len odkaz – stránky akcií sa načítavajú JavaScriptom |
  | Invia | len odkaz – výhrada vyťažovania textov a dát |
  | TUI.at | len odkaz na úvodnú stránku – podmienky zakazujú automatický zber aj hlboké odkazy |
  | Exim Tours | odkaz na first minute Kartago (eximtours.sk presmerúva na kartago.sk) |
- **Z našich ponúk** (bez ďalších požiadaviek, pre skupinu zvolenú 👥 Osoby): pri každej cestovke počet ponúk so zľavou,
  najvyššia zľava, počet first/last minute (podľa označenia cestovky; odlet do 21 dní = last minute) a top 5 zliav
  (% alebo €); sekcia **🔥 Najväčšie zľavy teraz** ich ukazuje ako bežné karty (📌 pripnutie, overenie).
- Týždenný e-mail má sekciu **🏷️ Končiace akcie** (akcie, ktoré končia do 14 dní).

## E-maily
**Raz týždenne, v pondelok ráno** príde súhrn: top 10 ponúk All Inclusive do budgetu, nové ponuky a
zlacnenia o ≥ 50 € od minulého súhrnu a akcie cestoviek, ktoré končia do 14 dní. Workflow ho vytvorí ako **GitHub issue** so štítkom `dovolenka`
(starší sa zatvorí) – GitHub ho pošle e-mailom vlastníkovi repozitára
(Watch → All activity, a e-mailové notifikácie zapnuté v GitHub Settings → Notifications).

Voliteľne aj priamy e-mail cez SMTP: v Settings → Secrets and variables → Actions pridajte
`MAIL_USERNAME` (napr. Gmail adresa), `MAIL_PASSWORD` (Gmail app password) a voliteľne `MAIL_TO`.
E-mail má `dovolenka.html` v prílohe.

Ručne hneď: Actions → Refresh → Run workflow (zaškrtnite „Poslať týždenný prehľad hneď“).

## Lokálne
```bash
pip install -r scraper/requirements.txt
python -m pytest -q scraper/tests
python scraper/run.py            # všetky zdroje
python scraper/promos.py         # akcie cestoviek (najviac raz denne)
python scraper/build_html.py     # -> dovolenka.html, otvorte v prehliadači
node tests/ui_test.js /tmp/shots # test stránky (Playwright + Chromium): dovolenka.html aj ?sample=1, 390/1280 px, svetlý/tmavý (všetky 3 záložky)
```

## Cloudflare Pages
Stránka beží na Cloudflare (Worker holiday-tracker so statickými súbormi, `wrangler.jsonc`; build beží cez `build.command` vo `wrangler.jsonc`, deploy command `npx wrangler deploy`): každý push do `main`
(aj dátové commity bota 2× denne) ju nasadí nanovo. Commity so `[skip ci]` Cloudflare nenasadzuje. Ikona (palma) je
v `site/icons/` a do `dovolenka.html` sa vkladá priamo, takže funguje aj na ploche mobilu.
