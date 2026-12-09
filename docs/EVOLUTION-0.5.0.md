# Genesis Evolution 0.5.0

## Co zůstává a co přibylo

Nasazení 0.4.0 je neměnný základ: shodný UUID světa, původní seed, Gemma Village,
všechna ID i dlaždice čtyř původních oblastí (včetně dříve nenavštívených).
Pojmenování, účty, souřadnice, AI, párování, vzpomínky, veřejná i soukromá pravidla,
legendy a kronika používají dosavadní tabulky. Nikde se nepřegenerují.

Na (62, 11) přejde nový klient krokem doprava do (64, 11); zpět krokem doleva.
Původní hraniční dlaždice (63, 11) se nemění. Průchod je explicitní obousměrná
hrana. Za ním je obdélník (64, 0)–(127, 63), ne nekonečný svět: dělení 8 × 8
používá Fibonacciho dvojice 5/3 a 3/2 na střídajících se osách. Sedm logických
území má rozdílné šířky a výšky. Nevytváří se celý terén dopředu. Jednotlivé
mapové bloky mají 8 × 8 dlaždic; v cache jich je nejvýš osm. Východní prostor
je průchozí i severně a jižně mimo původní pásy, bez povinného koridoru mezi
každou dvojicí území. Starší klient bez volby Evolution nadále vidí a hraje
původní rozsah. Nový klient při spojení s 0.4.0 nebo starší zkusí starší protokol.

## World DNA a originalita

ID a základní profil používají SHA-256, verzi 2, stabilní cestu a odvozený seed
(ze stále stejného UUID a původního seedu). DNA obsahuje biom, šest stupnic
0–100 pro převýšení, členitost, vlhkost, teplotu, vodu a vegetaci, typ dominanty
a nepovinný krátký motiv. Terén používá souvislé vrstvy šumu různých měřítek
a sdílené průchody na hranách; nepracuje jen s nezávislým házením dlaždic.
Výchozích je sedm profilů: les, louka, hory, mokřady, poušť, sníh a tajemná
krajina. Čtyři vyhrazené profily chrání minimální rozmanitost i s AI. Vizuální
zobrazení používá původní pixelartový styl a palety pro jednotlivé biomy.

Podobnost ≥ 0,84 je příliš vysoká: váhy 32 % biom, 25 % stupnice DNA,
18 % složení hrubého vzorku, 17 % jeho rozmístění a 8 % typ dominanty.
Shodný biom, dominanta a normalizovaný vzorek má skóre 1. Skóre se porovnává
nejdřív s nejvýše šesti pevnými referencemi a před prvním uložením také s již
uloženými oblastmi. Nad prahem se zkusí nejvýše jedna deterministická úprava,
jinak zůstane výchozí profil. Nejde o záruku celosvětové jedinečnosti.
Bez modelu rozhoduje výhradně seed. S modelem může před prvním uložením
výsledný návrh záviset na inferenci, dostupnosti a pořadí objevů. PostgreSQL
jednou uložené DNA ani provenienci už nepřepisuje. Cache a restart ho nemění.

Model je nepovinný, na přiblížení k novému kraji nejvýš jeden čekající požadavek
na oblast a jedna inference na server současně. Po 20 sekundách, při neplatném
JSON nebo obsazeném modelu vznikne deterministický kraj. Nevolá se na každém
kroku, nezdržuje ostatní hráče ani starou mapu. Předává se jen stručná struktura
bez účtů, soukromých replik, nástrojů či uživatelských URL. Přímý serverový
adaptér akceptuje pouze explicitní místní Ollamu; Bridge pro individuální
společníky dál funguje v1 až v3. Výstup nesmí měnit rozměry ani povolení.

## Paměť a mapa

Nové tabulky `xlop_evolution_region`, `xlop_evolution_visit` a
`xlop_evolution_event` se vytvářejí aditivně. Ukládají DNA, první skutečný
objev, unikátní návštěvy rolí, první schválený název a omezené návrhy AI ze
skutečné výpravy. Návrhy názvu, motivu, dominanty, osady nebo legendy zůstávají
fikcí; kanonické jméno může zapsat přihlášený hráč pouze ve své aktuální
navštívené oblasti. Schvalování legend se nemění. Nové návrhy nejsou automaticky
ve veřejné historii a nerozbíjejí terén. Hráč jménem ani AI legendou nepostaví
osadu; ekonomika, civilizace a federace nejsou v rozsahu.

Mapa dostává obrysy jen už objevených území; ukazuje skutečné rozměry, názvy,
hráče, viditelnou AI, tlačítka zoomu a návratu na celý svět. Detail nového terénu
se streamuje u vlastní postavy nebo u viditelné AI, kterou hráč právě sleduje.
Host může chodit, ale nemůže přejmenovávat území ani měnit celosvětový seznam objevů.

## Izolovaná zkouška, ne produkce

V checkoutu vývojové větve použij na izolovaném stroji Docker Engine 28+
a Compose s podporou `--wait`. Nepoužívej produkční soubor prostředí, certifikát
ani svazek. Pro provoz mimo localhost přistupuj tunelem, ne otevřeným portem:

```bash
(
  set -eu
  umask 077
  test ! -e .env.evolution-test
  test -z "$(docker ps -aq --filter label=com.docker.compose.project=xlop-evolution-test)"
  test -z "$(docker volume ls -q --filter label=com.docker.compose.project=xlop-evolution-test)"
  printf 'POSTGRES_PASSWORD=%s\nWORLD_PORT=4195\nWORLD_GENESIS_SEED=lyria-demo\n' \
    "$(openssl rand -hex 24)" > .env.evolution-test
  docker compose -p xlop-evolution-test --env-file .env.evolution-test up --build -d --wait
  curl -fsS http://127.0.0.1:4195/health
)
```

Otevři `http://127.0.0.1:4195`. Od brány (29, 11) sleduj původní
východní cestu až na (62, 11), vykroč dál, otevři **Přehled světa**, přibliž
objevený obrys a zkus pojmenovat kraj s testovacím účtem ve druhém prohlížeči.
Model se automaticky nestahuje ani nezapíná. Pro volitelný test místní
Ollamy lze v izolovaném Compose přidat vlastní službu `ollama` do privátní
sítě, mít tam již stažený `gemma3:1b` a nastavit
`WORLD_DNA_OLLAMA_URL=http://ollama:11434`; nepublikuj její port.
Pro nativní aplikaci běžící na stejném stroji lze použít explicitní loopbackovou
adresu. Parametr přijímá jen přesný povolený původ a ignoruje síťové proxy.

### Test upgradu a návratu

1. V oddělené syntetické instanci s 0.4.0 (`569769d9`) vytvoř profil,
   pojmenuj původní oblast, spáruj AI a vytvoř vzpomínku, legendu a položku
   v kronice. Zastav zápisy, ulož konfiguraci a `pg_dump -Fc`. Testuj obnovu
   do jiného svazku/databáze; kompatibilitu důležitých dat ověř i rozhraním hry.
2. V tomtéž testovacím projektu aktualizuj jen web/API. Porovnej všechny
   původní oblasti a připojení existující AI bez nutnosti párovat.
3. Pro čistý návrat spusť původní 0.4.0 proti ověřené předmigrační záloze v
   samostatném svazku. Před návratem zachovej také novou zálohu 0.5.0; starší
   server neumí zobrazit nová území. Spuštění staré verze proti živým 0.5 datům
   může po přihlášení osobu mimo původní rozsah přemístit zpět do vesnice.
   Pouhá změna obrazu tedy není způsob, jak zachovat nové objevy a pozice.

## Ověření veřejného rozhraní

Izolovaná zkouška přes dvě vrstvy Nginx a důvěryhodnou lokální CA ověřila HTTPS,
`__Host` cookie s `Secure`, `HttpOnly`, `SameSite=Strict`, WSS se správným
Origin a odmítnutí chybějícího/cizího Origin. Zůstává limit 32 herních socketů,
4 KiB příchozích zpráv, omezení kroků, chatu i inferencí. Produkční HP se při
zkoušce nekontaktoval. Před případným veřejným upgradem je třeba na skutečné
proxy zkontrolovat certifikát, WSS, limity otevření spojení a autentizace podle
důvěryhodně zjištěné adresy. Cizí `X-Forwarded-For` se nesmí automaticky
považovat za pravý. Veřejný chat je pořád veřejný a tyto technické kontroly
nenahrazují moderování či ochranu před distribuovaným zahlcením.

## Výkon a důkazy

Izolované lokální měření na cloudovém Intel Xeon Platinum 8573C, viditelných
~10 GB RAM, Python 3.12.16, PostgreSQL 17.12. Dva registrovaní WebSocket klienti,
stejná trasa 53 kroků na osobu v oblasti v1, srovnaný hash všech čtyř oblastí.
Měření nepoužívalo Ollamu, Nginx ani Docker; nic nevypovídá o výkonu fyzického HP.

| Trasa | p50/p95 kroků | CPU API | RSS API | DB po testu (bez WAL) |
| --- | ---: | ---: | ---: | ---: |
| 0.4.0, v1 | 28,13 / 61,16 ms | 1,51 s | 85,9 MiB | 8 615 603 B |
| 0.5.0, stejná v1 | 22,45 / 46,22 ms | 1,36 s | 85,1 MiB | 8 713 907 B |
| 0.5.0, v2 (163 kroků celkem na osobu) | 25,73 / 52,68 ms jen v2 | 4,62 s | 84,9 MiB | 8 754 867 B |

Obě relace prošly na (124,60) a shodly se na 28 nových blocích. Na 1 024
studených a 1 024 teplých čteních byla latence p50/p95 1,112/2,022 ms
a 0,0024/0,0055 ms, nejvýš osm bloků v cache, bez souborů terénu. Jde o jeden
reprodukovatelný vzorek, ne příslib zrychlení. Příkaz reprodukce:
`python tools/benchmark_evolution.py --baseline ../xlop-world-evolution-baseline --pg-bin /usr/lib/postgresql/17/bin`
(přesné volby viz `--help`). Fyzické měření Xeon E3 a samostatného 8GB profilu
zůstává před nasazením otevřené.

Skutečná Gemma 3 1B přes CPU Ollamu 0.40.14 v pokusu navrhla validní sněžný
profil a motiv. Po uložení do izolovaného PostgreSQL z restartu vzešel stejný
blok a provenience `ollama`. Lokální test používá `XLOP_TEST_OLLAMA_URL` a
`XLOP_TEST_DATABASE_URL` v `backend/tests/test_evolution_state.py`; běžné CI
nepotřebuje model ani GPU. V testu se zvlášť ověřují neplatný návrh, nedostupný
model, souběžný zápis a zachování původní mapy.

## Snímky

Chromium s vývojovým klientem a syntetickým WebSocket přehrával skutečné
výstupy generátoru pro demonstraci palet a uspořádání. Nezobrazuje veřejný svět.

![Šest krajin s odlišným rozložením a barvami](evolution/terrain.webp)

![Přehled území a přiblížení na mobilu](evolution/atlas-mobile.png)
