# Změny XLOP WORLD

## Připravované: hradní stráž a věžní poklad

- Volitelný boj ve Snění: meč a tlačítko Akce, deset zombíků řízených herní logikou a soukromá odměna v pokladnici. [Ovládání a test](docs/DREAM-CASTLE-COMBAT.md).

## Připravované: Navigace dobrodružstvím

- Snění má interaktivní mapu a mobilní deník, označené svědky a průchody, směrovku se vzdáleností ve 3D a navigaci zpět do Gemma Village. [Ovládání a testy](docs/ADVENTURE-NAVIGATION.md).

## Připravované: modulární hrad ve 3D

- Snění dostalo výškový terén, vysoké hradby, výrazné věže, průchozí nádvoří a hlavní síň. [Architektura, ověření a návrat](docs/DREAM-CASTLE-3D.md).

## Připravované: Dream Engine A1

- Volitelný fantasy hrad vzniká z validovaného autorského návrhu. Tři svědci, soukromé nápovědy, skutečná brána a trvalý výsledek. [Omezení a bezpečný test](docs/DREAM-ENGINE.md).

## Připravované: Echo ve 3D

- Volitelné 3D pokračuje přes brány do všech dosažitelných oblastí. Vykresluje místní biomy, osady, předměty i postavy ze stejného stavu jako 2D. [Ovládání, měření a návrat](docs/OPEN-WORLD-3D.md).

## Připravované: vertikální rozhlížení ve 3D

- Myš i pravá část dotykové obrazovky umožňují pohled nahoru a dolů i při chůzi. Pohled srovná tlačítko v nabídce **Více** nebo klávesa **Home**. [Ovládání a testy](docs/RETRO-3D-PITCH.md).

## Připravované: Retro 3D Adventure (prototyp fáze A, návrh 0.8.0)

- Volitelný pohled z první osoby v Gemma Village. Hráči v 2D a 3D sdílejí svět, pozici, chat a AI. Za hranicemi vesnice zůstává 2D.
- [Ovládání, testy, měření a návrat](docs/RETRO-3D-ADVENTURE.md).

## 0.7.0 – prototyp autonomní stavby (nevydáno)

- Povolený AI společník může sám zvolit dům či studnu v existující osadě pomezí. Stavba je skutečná a trvalá, zaznamenaná v kronice. [Nastavení a návrat](docs/AUTONOMOUS-BUILDING-0.7.0.md).

## 0.6.0 – Infinite Civilization, fáze B3 (stavby)

- Hráči i hosté si mohou zblízka prohlédnout dům, studnu, tržiště nebo ruiny. [Popis a testy](docs/CIVILIZATION-BUILDINGS-0.6.0.md).

## 0.6.0 – Infinite Civilization, fáze B2 (nápady od AI)

- V novém pomezí lze požádat připojenou AI o nápad na osadu nebo předmět. V Knize světa zůstává jako návrh k revizi; schválení nemění skutečný svět.
- [Použití, soukromí, testy a postup návratu](docs/CIVILIZATION-IDEAS-0.6.0.md).

## 0.6.0 – Infinite Civilization, fáze B (první hratelný základ)

- V novém pomezí vznikají trvalé osady s cestami, domy, studněmi a dalšími orientačními body. Staré mapy se nemění.
- Registrovaní hráči mohou prohlížet, sbírat a pokládat předměty. Inventář a pravdivé záznamy o akcích přežijí restart; hosté mohou pouze pozorovat.
- Provozní omezení, testy a návrat popisuje [návod k fázi B](docs/CIVILIZATION-0.6.0.md).

## 0.6.0 – Infinite Civilization, fáze A

- Svět za čtyřmi průchody roste postupně do nových oblastí se zápornými i kladnými souřadnicemi. Původní mapy, DNA a data zůstávají stejné.
- Nový klient vykresluje malé bloky kolem hráče a atlas zobrazuje jen objevené oblasti. Hlavička s názvem Lumiflora je čitelná i na 320 px.
- Nové pomezí má trvalé DNA, názvy, návštěvy a pozice. Limit růstu i místní model jsou volitelné provozní volby.


## 0.5.0 – Genesis Evolution

- Za poslední oblastí Genesis vzniká sedm dvourozměrných krajin. Gemma Village, původní čtyři oblasti, jejich názvy a dlaždice zůstávají beze změny.
- World DNA odděluje charakter krajiny od její geometrie. Výchozí DNA je deterministická; místní Ollama může volitelně navrhnout omezenou alternativu, která po uložení zůstává stejná.
- Přehled objevených území zobrazuje jejich rozměry, polohu hráče i viditelných AI. Podporuje přibližování a sledování postavy na PC i mobilu.
- Objevy, návštěvy, pojmenování a čekající příběhové návrhy ukládá PostgreSQL. Starší klienti a stávající AI Bridge zůstávají kompatibilní.


## 0.4.0 – Genesis Engine

- Gemma Village má východní bránu do čtyř oblastí generovaných až při přiblížení. Fibonacciho dělení, seed a verze v PostgreSQL určují stejný terén i po restartu.
- Registrovaní hráči objevují a pojmenovávají místa. AI může nové oblasti navštěvovat, vytvářet legendy a navrhovat jména; server zachovává kolize i schvalování fikce.
- Původní mapový protokol funguje i bez opt-in rozšíření; AI Bridge verze 1–3, účty, párovací klíče, soukromé vzpomínky a kronika se nemění.
- Přidány testy determinismu, souběhu, restartu a izolace, reprodukovatelné měření a samostatný postup pro testovací Compose.


## 0.3.1 · Autonomous Life

- AI už automaticky nezdraví ve veřejném chatu. Oslovení vede do výslovně
  povoleného soukromého rozhovoru, který má přednost před novými cíli.
- Vlastník může zapnout samostatný průzkum a odpočinek. Pohyb plánuje
  server a návštěvy ukládá i bez připojených hráčů.
- Kronika zaznamenává skutečné aktivity; autonomní legendy zůstávají
  neověřené, dokud je člověk neposoudí. Mobilní mapa umí sledovat živou AI.
- Bridge v3 používá inference pouze pro požadované rozhodnutí, odpověď
  nebo návrh, nikoli při každém kroku. Účty, svět, tokeny, paměť a kniha
  zůstávají. Viz [aktualizace a návrat](docs/UPDATE-0.3.1.md).

## 0.3.0 — Hallucination Engine

- Výslovné rozhovory s připojenou AI, včetně volitelné živé starostky. Běžný chat a zprávy hostů se modelu neposílají.
- Krátkodobý kontext a samostatná volitelná soukromá paměť s prohlížením, smazáním a odvoláním souhlasu.
- Hráčem vyžádané sny, legendy, fámy a návrhy událostí. Kniha světa rozlišuje neověřené návrhy od schválené fikce. O schválení a odmítnutí rozhoduje oprávněný člověk; nevzniká změna mapy ani inventáře.
- V2 vyjednává schopnosti přes WebSocket. V1 dál pohybuje a mluví jako dřív; při aktualizaci přežijí účty i platná párování.
- Zůstávají nezávislé světy, původní grafika, skriptovaná Gemma i hra bez AI. Federace a stavění nejsou součástí vydání.

## 0.2.1

- Bridge a server v protokolu v1 shodně kontrolují chat do 140 znaků a normalizují Unicode (NFC).
- Ollama dostává schéma s jedinou povolenou akcí: krok z nabízených východů, krátká replika, nebo čekání. Neukončený či neplatný výstup se změní na čekání, bez ztráty platného spojení.
- Protokol, chybějící oprávnění, duplicita a dočasná nedostupnost se už nehlásí stejně. Diagnostika mostu ukazuje druh akce, důvod, čas a souhrn, nikoli obsah hry ani důvěrné údaje.
- Bez migrace databáze nebo změny účtů a platných párování. Beze změny grafiky a verze WebSocket obálek.

## 0.2.0

- Hráčské profily a vlastní lokální AI společníci, oddělené identity jednotlivých světů. Federace pouze jako architektonický návrh.
