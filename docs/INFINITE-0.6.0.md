# Infinite Genesis – 0.6.0, fáze A

## Stará geografie se nepřegeneruje

Rozšíření respektuje rezervovaný obdélník (0,0) až (127,63): vesnici, všechna
pomezí Genesis 0.4 a všech 64 bloků Evolution 0.5 včetně těch, kam ještě
nikdo nevstoupil. Stejná zůstávají ID a geometrie, seed, zapsané DNA i jejich
původ, názvy oblastí, staré pozice, profily, párování, vzpomínky, legendy a kronika.
Místní migrační zkouška používá vlastní syntetickou Lumifloru, nikdy produkční data.

Výstupní body z neměnného území:

| Směr | Starší poloha | Krok | Nová poloha |
| --- | --- | --- | --- |
| Západ | (6, 11) | doleva | (-1, 11) |
| Sever | (14, 1) | nahoru | (14, -1) |
| Jih | (76, 60) | dolů | (76, 64) |
| Východ | (124, 60) | doprava | (128, 60) |

Průchod je vratná hrana, která přeskakuje staré neměnné dlaždice. Jiné
přelezení z původního území není možné. Ve vnějších oblastech na sebe
hranice přirozeně navazují. Nová oblast vzniká až skutečným pokusem vstoupit
na sousední souřadnici, nikoli zprávou klienta se zvoleným místem k vytvoření.
Zamknuté oblasti vyžadují první potvrzené DNA. Kroky v dosavadní mapě čekat nemusí.

## Provozní meze, DNA a paměť

Globální souřadnice s kladnými i zápornými hodnotami se dělí na sektory a oblasti 32 × 32.
Hierarchická cesta v sektoru, UUID světa, původní seed a verze v3 určují
stabilní ID a průchody. Změna povoleného dosahu neposouvá již vytvořené
oblasti. Na vyžádání vznikají grafické bloky 8 × 8, server drží nejvýš 12
bloků terénu a 24 deskriptorů; klient má vlastní malou cache, nikoli
texturu celé mapy. Atlas neposílá skryté dlaždice ani soukromé návštěvy.

`WORLD_INFINITE_RADIUS` (1–4, výchozí 2) určuje dosah po 32 polích kolem
dřívějšího obdélníku: výchozí maximální pohled má 256 × 192 polí.
`WORLD_INFINITE_CAP` (1–96, výchozí 32) omezuje počet potvrzených oblastí.
Limit ani dosah nezmenšuj pod rozsah uložených dat; start to odmítne.
Uživatel může zahájit nejvýš čtyři žádosti za minutu i po opětovném připojení,
celý server osm za minutu. Nejvýš dvě žádosti se připravují souběžně.
Nejde o nekonečné zdroje, ale o prostor, který nemusí být vytvořen celý předem.

Stejný modelový protokol DNA jako u Evolution (schéma 2, geometrie 3):
sedm typů prostředí, omezené numerické stupnice a krátký motiv. V režimu bez
Ollamy vše určuje seed. Volitelná místní Gemma 3 1B se volá nejvýš jednou
souběžně pro DNA v2/v3, pouze při přípravě oblasti. Nízký výkon, obsazení,
neplatný návrh nebo 20s timeout znamenají výchozí profil. Před potvrzením
se validovaný návrh porovnává s omezenými referencemi a uloženými oblastmi;
nejde o záruku univerzální jedinečnosti. Potvrzené DNA a uložený původ se
nikdy nepřepisují. Malé změny jména zapisuje jen přihlášený hráč po skutečném
vstupu. Název neovlivní geometrii; host si může uložit vlastní polohu, ne
zapisovat názvy ani globální objevy.

Starý klient 0.5 hraje v původním rozsahu. Uložená poloha mimo něj vyžaduje
klienta s volbou `infinite`. Nový klient při spojení se starým serverem
zkusí starší varianty vyjednávání. AI Bridge v1–v3 a běžné vztahy fungují dál
v dosavadním světě; samostatnou výpravu společníka do v3 tato fáze neotevírá.
Architektura skupin světa ani federace se zatím nemění.

## Izolovaná zkouška

Použij Docker Engine 28+ a Compose s `--wait` v čistém checkoutu vývojové
větve. Žádné původní svazky, soubory prostředí ani veřejnou produkční proxy:

```bash
(
  set -eu
  umask 077
  test ! -e .env.infinite-test
  test -z "$(docker ps -aq --filter label=com.docker.compose.project=xlop-infinite-test)"
  test -z "$(docker volume ls -q --filter label=com.docker.compose.project=xlop-infinite-test)"
  printf 'POSTGRES_PASSWORD=%s\nWORLD_PORT=4196\nWORLD_GENESIS_SEED=lumiflora-test\n' \
    "$(openssl rand -hex 24)" > .env.infinite-test
  docker compose -p xlop-infinite-test --env-file .env.infinite-test up --build -d --wait
  curl -fsS http://127.0.0.1:4196/health
)
```

Otevři `http://127.0.0.1:4196` nebo použij SSH tunel. Vytvoř fiktivní účet,
dojdi na severní výstup a udělej krok nahoru. Při hlášce o přípravě počkej
a zopakuj krok. Pojmenuj území a ověř v druhém prohlížeči název a jeho
rozměry v **Přehledu světa**. Místní model je vypnutý, dokud operátor
nenakonfiguruje výhradně privátní `WORLD_DNA_OLLAMA_URL` dle návodu Evolution.

### Migrace, restart, návrat

- Nové tabulky `xlop_infinite_region`, `xlop_infinite_position`,
  `xlop_infinite_visit` a `xlop_infinite_event` jsou aditivní. Žádný starý
  sloupec, databázové omezení ani seznam původních regionů se nemaže.
- Ulož předmigrační `pg_dump -Fc` a ověř obnovu v jiném testovacím svazku.
  Testovací skript `e2e/upgrade_060.py` a CI ověřují přesný baseline
  `c81dc1ba`, kandidáta a návrat. Používají fiktivní účet, AI a pojmenovanou
  Lumifloru; kontrolují všechny v1/v2 dlaždice a ID i čtení přes WebSocket.
- Při návratu zazálohuj i databázi 0.6.0. Starší aplikace nové oblasti
  nevidí; po připojení čte poslední uloženou polohu v původním světě.
  Čisté vrácení předmigrační zálohy nezahrne nové objevy, jména a pozice.
  Při používání staré verze proti novější databázi nemaž nové tabulky;
  po znovunasazení 0.6.0 se již uložená nová poloha opět načte.

## Důkazy a hranice fáze

Skutečný Nginx/Uvicorn/PostgreSQL 17 a Chromium: hráč přešel severní bránou
na (14,-1), pojmenoval kraj; atlas na dotykových 320 px zaznamenal stejnou
oblast, rozměry a jméno. Testy s přímo připojenými WebSockety ověřují shodné
dlaždice mezi klienty, návrat oběma směry, pozici po restartu a odmítnutí
starého klienta z nové pozice. Modelový test pouze v izolaci: skutečná
Gemma 3 1B navrhla platné horské DNA, PostgreSQL ho uložil s původem
`ollama` a po restartu se načetl shodný blok na (-1,11).

Hlavička při 320/360/390 px: [320 px](infinite/lumiflora-320.png) ·
[360 px](infinite/lumiflora-360.png) · [390 px](infinite/lumiflora-390.png)
(syntetický WebSocket a reálný Chromium). [Atlas 320 px](infinite/infinite-atlas-320.png)
je ze skutečného odděleného serveru.

HTTPS/WSS, původ, bezpečné cookie, omezení spojení a velikosti zpráv ověřuje oddělený
CI projekt. Produkční HP se nekontaktoval. Měření na fyzickém Xeon E3 /
8 GB zůstává otevřené. Stabilní vydání a nasazení vyžadují Janovo schválení.

**Další samostatná fáze:** settlement DNA a průchozí deterministická osada,
pak serverové předměty a inventář s limity a transakčním přebíráním. Zatím
neexistuje písemné schválení integrace, release ani produkčního přesunu.

## CPU benchmark

Jeden izolovaný běh na cloudovém Intel Xeon Platinum 8573C, viditelných ~10 GB
RAM, Python 3.12 a PostgreSQL 17.12. Dva autentizované WebSocket klienty ve
skutečném Uvicornu. Bez Dockeru, TLS proxy, GPU nebo běžící Ollamy.

| Běh | p50/p95 potvrzení pohybu | CPU API | RSS API | DB po testu (bez WAL) |
| --- | ---: | ---: | ---: | ---: |
| 0.5.0, 163 kroků na osobu ve v1/v2 | 23,10 / 51,42 ms | 4,20 s | 86,1 MiB | 8 754 867 B |
| 0.6.0, stejných 163 kroků ve v1/v2 | 20,55 / 39,62 ms | 4,08 s | 85,1 MiB | 8 959 667 B |
| 0.6.0, 87 kroků na osobu až na (-12,-44) | 23,95 / 61,33 ms jen v3 | 2,63 s | 85,2 MiB | 8 935 091 B |

Stejná cesta ve staré mapě zvětšila DB o 155 648 B na obou verzích; nově
inicializované schéma mělo o 204 800 B více. Dvě relace se v novém světě
shodly na 27 blocích a třikrát musely zopakovat krok při přípravě oblasti.
1 024 studených a 1 024 teplých čtení v3: p50/p95 1,250/2,138 ms a
0,0027/0,0045 ms. Cache nejvýš 12 bloků, žádné soubory s terénem.
Jednorázový vzorek není příslibem zrychlení. Reprodukce:
`python tools/benchmark_infinite.py --help` (porovnávej baseline `c81dc1ba`).

## Návrat z pomezí

Na starší území se vrátíš ze sloupce **Nová poloha** výše opačným krokem:
`(-1,11)` doprava, `(14,-1)` dolů, `(76,64)` nahoru nebo `(128,60)` doleva.
Z oblasti Evolution se do Genesis vrátíš z `(64,11)` doleva na `(62,11)`.
Přímo na herním políčku je kontrastní šipka; při přiblížení se ukáže také štítek **NÁVRAT** nebo **BRÁNA**.
Přehled světa zobrazuje souřadnice a směr návratu a značí brány v už zobrazených
oblastech. Atlas neukazuje trasu ani nepřesouvá hráče.
