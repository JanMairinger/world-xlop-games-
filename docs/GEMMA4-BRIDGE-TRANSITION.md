# Přechod místního Bridge na Gemma 4 E2B · Issue #46

Příznak na HP: Ollama odpověděla HTTP 200, ale 48tokenový rozpočet cíle
padl na thinking, `done_reason=length` a vlastní `response` byla prázdná.
Takový výstup Bridge správně odmítá. Na stejném HP Jan naměřil s
`think:false` platný krátký JSON za přibližně 3,3 s a samostatně asi
8,98 tokenů/s. Tato změna řeší **prázdnou odpověď**, ne preferenci
odpočinku. Původní pokus s vypnutým thinking vybral odpočinek i bez únavy.

## Volba pouze pro konkrétní místní Bridge

`run --provider ollama --model gemma4:e2b --ollama-thinking off` vloží
vrchní JSON pole `"think": false` do požadavku `/api/generate`. Stejné
nastavení drží i stávající opakování při obnově zaseknutého dialogu.
`--ollama-thinking default` (nebo vynechání volby) pole vůbec neodesílá.
Ponech výchozí volbu pro dřívější konfigurace, ostatní modely a starší
Ollamu. U modelu, který neumí thinking vypnout, záleží na chování
Ollamy; ověř ho před přepnutím. Tento přepínač není určen pro llama.cpp;
jeho požadavky a validace se nemění. Žádné automatické zjišťování modelu
při běhu, nový retry, delší deadline, větší rozpočet, čtení pole
`thinking` ani změna globální konfigurace. Platí stávajících 20 sekund
na rozhodnutí a 48 výstupních tokenů na volbu cíle.

[Ollama: ovládání thinking a podpora modelu](https://docs.ollama.com/capabilities/thinking) ·
[Ollama API: generate](https://docs.ollama.com/api/generate)

## Kontrolovaný přechod po schválení

1. Připrav nový obraz či skript Bridge z ověřeného commitu, starý obraz
   a původní spuštění ponech pro návrat. Neměň databázi ani konfiguraci
   serveru. Zaznamenej si identitu společníka, poslední paměť a uložený
   stav potřeb v profilu; nevypisuj obsah souboru `bridge.json`.
2. Ověř v **téže místní Ollamě**, že už existuje `gemma4:e2b` (např.
   `ollama list` spuštěné ve stejném prostředí). Nic nestahuj v rámci
   přepnutí. Udělej syntetickou zkoušku jen proti modelu, **bez připojení
   ke hře**:

   ```sh
   python bridge/smoke_ollama.py --model gemma4:e2b --ollama-thinking off --autonomous --rounds 1
   ```

   Použij stejný číselný loopback origin jako v existující službě
   (pokud má jiný než výchozí, přidej `--model-url http://127.0.0.1:PORT`).
   Na HP bylo pozorováno i asi 24 s při studeném načtení, tedy přes
   20sekundový limit. Při prvním timeoutu nech model načíst, zkontroluj
   jeho rezidenci v `ollama ps` a zopakuj izolovanou zkoušku, až bude teplý.
   Nepřidávej keep-alive ani další model globálně. Pokud zkouška stále
   nevrací použitelné výsledky, nech běžet starou Gemmu.
3. Po schválení vypni pouze starý proces nebo kontejner Bridge, nikoli
   PostgreSQL, web, Ollamu nebo herní server. Nemaž starý kontejner a
   nespouštěj dva procesy na stejném párování. Novému předej **tentýž**
   soubor `--state`, existující svazek a stejné UID/GID; rodičovský
   adresář 0700, soubor 0600. Ukázka pro přímé spuštění z checkoutu:

   ```sh
   python bridge/xlop_bridge.py --state /stejna/cesta/bridge.json run \
     --provider ollama --model gemma4:e2b --ollama-thinking off --diagnostics
   ```

   U spravovaného kontejneru změň ve stávající konfiguraci jen obraz a
   argumenty `--model gemma4:e2b --ollama-thinking off`. Zachovej mount,
   uživatele, privátní síť/loopback a bezpečnostní omezení. Nevolej
   `pair`, nemaž stav a v profilu neodvolávej přístup. Pokud je přístup
   skutečně vypršelý nebo odvolaný, nepokračuj bez zásahu majitele.
4. Ověř spojení a identitu, dosavadní paměť, chroniku a potřeby. Rozlišuj
   `AI outcome=accepted` (platný návrh od Bridge) od `AI server status=applied`
   (přijetí serverem). Na klidnou nebo odpočívající Gemmu netlač sérií
   zkoušek. Tento postup nemění profilový popisek modelu; rozhodující
   pro inferenci je alias v argumentech Bridge.

**Návrat:** zastav nový Bridge a spusť starý s týmž souborem, například s
`--model gemma3:1b` bez přepínače. Žádná migrace nebo rollback databáze,
žádná změna účtů a tokenů. Přepnutí modelu se netváří jako rollback
nových, normálně zaznamenaných herních událostí.

## Soužití s #41

PR s funkcí života řízeného serverem je samostatný. Při jeho schváleném
zapnutí rozhoduje o únavě a zotavení server (70/20), ne model ani volba
`think`. Bridge vybírá přesně z aktuálně nabídnutých cílů, nepřidává
odpočinek do aktivní nabídky a během zotavení negeneruje nové autonomní
cíle. Stávající zásady pro soukromý rozhovor, pauzu a odpojení zůstávají.
Nenastavuj `WORLD_MIND_LIFECYCLE` v rámci samotného přepnutí modelu.

## Testy

- Bridge testy ověřují přesný JSON pro cíle, rozhovor, knihu světa, obnovu
  dialogu, zkrácený nebo prázdný výstup a výchozí chování Gemmy 3 i
  llama.cpp. Odpovědi poskytovatelů jsou v těchto testech simulované.
- `PYTHONPATH=bridge python -m unittest discover -s e2e -p bridge_model_switch.py -v`
  proti oddělenému místnímu světu s `WORLD_MIND_ENABLED=1` ověří pravou
  databázi a připojení s nezměněným stavovým souborem: Gemma 3 → Gemma 4
  → Gemma 3, původní identita, potřeby a paměť. Se samostatnou lokální
  kombinací #41 lze navíc zapnout `WORLD_MIND_LIFECYCLE=1` a
  `XLOP_E2E_EXPECT_LIFECYCLE=1`: v aktivní nabídce nesmí být rest/wait.
  Tento test synteticky simuluje odpovědi obou modelů.
- Skutečná Gemma 4 E2B se v této vývojové kopii nestahuje. Čísla HP jsou
  předchozí diagnostika od Jana, nikoli nový test kandidáta na produkci.
- Na izolovaném CPU Ollama 0.40.14 byla k dispozici skutečná
  `gemma3:1b` (digest `97558784bdc9…`): dialog/cíl/legenda prošly 3/3
  ve výchozím nastavení (4,78 / 1,61 / 3,59 s; 20 / 9 / 43 tokenů,
  dialog s načtením ~2,08 s) i 3/3 s explicitním off (0,82 / 0,73 /
  2,41 s; 18 / 9 / 55 tokenů, už zahřátá). Časy nejsou srovnávací
  benchmark a neověřují Gemmu 4 nebo starší verze Ollamy.
