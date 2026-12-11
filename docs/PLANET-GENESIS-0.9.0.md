# Planet Genesis Engine 0.9.0 · Echo, fáze A

Echo má pevný **rovníkový obvod 480 000 m**. Jeden herní krok o jednu dlaždici představuje na základní mřížce **0,25 m** (4 dlaždice/m, 16 dlaždic/m²). V datovém kontraktu je to 1 920 000 intervalů po 250 mm na rovníku. Geometricky ideální koule vychází na poloměr přibližně 76 394,37 m, průměr 152 788,75 m a plochu 73 338,60 km². Ekvivalent plochy asi 1,173 bilionu plochých čtverců není počet alokovaných dlaždic a není to předepsaný počet buněk globální mřížky.

Zdroj: [schválené zadání #32](https://github.com/JanMairinger/world-xlop-games-/issues/32), 11. prosince 2026. Gemmina fikce o dvouhodinovém dni a údaji 240 km/h inspirovala jméno a rozměr; **pevným pravidlem je výslovně schválený rozměr**, nikoli další modelové odpovědi. Rok, počet měsíců, družice a klima nejsou stanoveny. Nevznikají hodiny, změny oblohy ani další planety.

## Autorita, data a API

- Echo v1 je jedna aditivní řádka v PostgreSQL na stávající UUID světa. Schéma ukládá verzi, jméno, celočíselný obvod, hranu dlaždice, verzi souřadnic a původ. Zobrazené rozměry jsou odvozené. SQL odmítne přepsání pevných hodnot; herní server nemá rozhraní pro změnu velikosti (ani pro administrátora). AI navrhuje DNA krajiny, ne Planet DNA.
- **Pevná hratelná oblast fáze A:** x ∈ [−128, 256), y ∈ [−128, 192). Tedy 384 × 320 polí, místní výřez 96 × 80 m. Existující souřadnice zůstávají totožné. Na okraji není přetočení ani teleport. Výchozí provozní výřez je jen 256 × 192, podle nezměněného nastavení WORLD_INFINITE_RADIUS. Počet potvrzených oblastí nadále omezuje WORLD_INFINITE_CAP (výchozí 32), nikoli plocha planety. Atlas kreslí pouze oblasti odhalené dosavadním protokolem, ne všechny potenciální buňky.
- Hranice se kontrolují ještě před vyhledáním terénu, vložením deskriptoru do cache či zadáním inference; současná autorita směru a průchodnosti se nemění. Oblast 32 × 32 (8 × 8 m) musí uvnitř výřezu ležet celá, stejně jako její podřízené bloky 8 × 8 (2 × 2 m). Tvorba staveb a položek stále vyžaduje potvrzenou oblast a serverovou kontrolu místa.
- GET /api/v1/planet zveřejňuje stejný kontrakt pro klienty, včetně pevného a provozního výřezu a limitu oblastí. Neobsahuje mapu, osobní data ani neodhalené oblasti. Starší klient nemusí endpoint volat. Starší server může vrátit 404 a atlas pak DNA neukáže. Ostatní HTTP, WebSocket a AI Bridge protokoly se nemění. Vlastní mapy mimo kanonický zděděný svět žádné Echo automaticky nedostávají.
- Migrace při startu ověří dosah existujících dat včetně podepsaných pozic, staveb a položek. Stávající regiony musí mít původní kanonickou geometrii a seed; uložená podepsaná pozice musí být v povolené potvrzené oblasti. Při nesouladu se aplikace nespustí s chybou Planet Genesis/Infinite Genesis. Data se neořezávají, nemažou ani nepřemisťují. Pokud je příčina příliš malý provozní radius/cap, obnov poslední platné nastavení v izolaci; neupravuj přímo uložené pozice.

## Původní herní geometrie zůstává

Brány zkracují graf existující mapy: západ (6,11) → (−1,11), sever (14,1) → (14,−1), jih (76,60) → (76,64), východ (124,60) → (128,60). Jsou vratné a nejsou fyzickým měřením vzdálenosti. Současný limit kroku 125 ms dává horní mez 2 m/s ve volném terénu; ovládání může reálně chodit pomaleji. Kamera Retro 3D a modely budov stále používají stylizované rozměry: chodidlo 0,25 m není pokyn ke změně výšky očí ani kolizí. Fyzickou velikost budov, kameru a případnou jemnější geometrii řešit zvlášť, bez posunu uložených dlaždic. Zeměpisný rovník není nyní dosažitelný.

## Návrh fáze B k revizi: cube-sphere

- **Nedoporučuji obdélníkový torus:** je levný, ale jeho dvě smyčky nemají póly ani topologii koule. Mřížka délka/šířka má jednoduchý obvod, ale u pólů degeneruje a zkresluje plochu. Equal-area hierarchie (např. HEALPix) je lepší pro jednotné plochy a globální analýzu, ale převod hran, orientace a zachování čtvercových chunků jsou pro současný renderer náročnější.
- **Preferuji šest čtvercových stěn s promítnutím na kouli.** Kanonická adresa je (verze, face, u, v): celočíselné souřadnice se samostatnou neměnnou orientací každé stěny. Přechod stěnou je konečná tabulka orientací; otočí/v případě potřeby obrátí index hrany a převede směr. Rohy nemají diagonální přechody. Sousedé musejí být navzájem vratní; čtyři stěny tvoří rovníkovou smyčku. Buňky se nesdílejí, sdílejí se pouze hrany nebo geometrické vrcholy. Tím nevzniknou dvě adresy pro jednu buňku.
- S centrální ekviangulární projekcí lze na **rovníkové linii vrcholů** rozdělit čtyři stěny po 480 000 intervalech, tedy přesně 1 920 000 intervalů. Při stejném počtu řádků a sloupců by byla logická doména 6 × 480 000² buněk; **není to metrických 0,25 m na každé hraně**. Zkreslení plochy a délky je nutné změřit a zveřejnit. Kdyby měl být prioritou přesný plošný krok po celé kouli, je nutný jiný počet/lokální variabilní členění. Přesná síť všude shodných plochých čtverců na kouli možná není. Volba metriky mimo rovník patří k revizi B, ne do tiché změny fáze A.
- Stávající podepsané souřadnice se přeloží do jednomu vyhrazeného lokálního výřezu jedné stěny daleko od švů; souřadnice, uložené regionové ID a dlaždice mají zachovaný kompatibilní adaptér a neprocházejí novou projekcí. Nové regiony mají vlastní verzi kanonické adresy. Alias mimo vyhrazený adaptér se odmítne. Hierarchii, rozdílné měřítko a švy ověřit na malé syntetické kouli: úplná rovníková smyčka, každá hrana v obou směrech, návazné chunky, žádné duplicity, konzistence mezi klienty a přesný rollback. Žádné generování milionů kroků nebo buněk.

## Nasazení po schválení a návrat

Fáze A nemění soubor mapy, seed, UUID, data Gemmy, její spárování ani soukromou paměť. Nevyžaduje novou konfiguraci nebo AI. Připrav a kontrolním součtem ověř zálohu PostgreSQL; proveď zkušební obnovu do oddělené databáze. Proveď nejprve místní scénář v novém Compose projektu (nikdy se svazky produkce): v checkoutu přesného předchozího main spusť ověření pomocí **bash e2e/planet_compose.sh CESTA_K_PŘEDCHOZÍMU_CHECKOUTU**. Po startu zkontroluj /health a /api/v1/planet, obnovu existujících souřadnic a přechod severní bránou. Pokud aktuální server po migraci nenaběhne, zastav pokus; nesahej na původní pozice. Pro binární rollback spusť dřívější aplikaci na stejné databázi, planetovou tabulku nech beze změny. Obnova z původní zálohy je odlišná operace a nepřenese mezitím vzniklé záznamy.

## Výkon

Nativní izolovaný PostgreSQL 17.12 + Uvicorn, Linux/CPU Xeon Platinum 8573C, bez GPU a bez Ollamy. Shodný seed, dvě relace, 87 kroků každá do (−12,−44), 27 stejných chunků a stejný hash terénu, 3 očekávaná odmítnutí s přípravou. Jeden vzorek, **není to měření HP ani důkaz zrychlení**.

| Metrika | 0.7, integrovaný main | Planet Genesis A |
|---|---:|---:|
| p50/p95 potvrzení pohybu | 21,74 / 50,36 ms | 24,33 / 42,53 ms |
| API CPU na celé trase | 2,18 s | 2,46 s |
| Špičkové RSS API | 88 688 KiB | 87 604 KiB |
| Nárůst PostgreSQL po průchodu | 131 072 B | 131 072 B |
| Základ databáze před průchodem | 9 057 971 B | 9 098 931 B |

Navíc vzniká jen jedna řádka a schéma (ve vzorku 40 KiB před průchodem). Paměť terénu zůstává omezena původní LRU cache 12 chunků a 24 deskriptorů; nulové generování při startu. Měření lze zopakovat pomocí **python tools/benchmark_planet.py --baseline CESTA --pg-bin /usr/lib/postgresql/17/bin**. Klient načítá malý popis jen při prvním použití Atlasu.

Testy: hraniční oblasti a typy bez alokace, ID a aliasy, předčasné odmítnutí inference, API bez zápisu, omezení v databázi, skutečný PostgreSQL upgrade/restart/rollback/obnova a dva prohlížeče Chromium s původním 2D/3D stavem.

- [Atlas na desktopu](planet-genesis/echo-atlas-desktop.png) · [Atlas při šířce 320 px](planet-genesis/echo-atlas-mobile.png) (Chromium, dotyková emulace, ne fyzický telefon).
- [Výchozí a naměřená data](planet-genesis/benchmark.json).
- V izolované nativní zkoušce byly po migraci, restartu, downgrade, znovunasazení a obnově zálohy shodné řádky profilu, soukromé paměti, legendy, kroniky, severního regionu, pozice, návštěv, osady, inventáře a jedné stavby. SHA-256 normalizovaných buněk včetně ID a průchod bránou se nezměnily. Prošly také 17 cílených testů serveru a Chromium test se dvěma oddělenými relacemi a přepnutím 2D/3D.
