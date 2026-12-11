# AI Bridge: obnova zacykleného dialogu (#30)

Gemma odpovídala 365 i na otázku o noční obloze. Není prokázáno, že šlo o chybu Ollamy: na syntetické reprodukci model napodoboval dvě odpovědi v dodané historii. Číslo ani fikce v dialogu nejsou kanonická data světa.

## Chování

- Sleduje se pouze jedna autorizovaná historie z aktuálního požadavku: nejvýš pět replik. Při třech po sobě shodných odpovědích na odlišné otázky (včetně právě vygenerovaného návrhu) most jednou požádá znovu. Normalizace sjednocuje velikost písmen, mezery a okrajovou interpunkci.
- Detektor je konzervativní: stejné otázky, velice podobné formulace, zopakování na vyžádání, běžná potvrzení a legitimní číselné otázky nezastavuje. Z toho důvodu může přehlédnout cyklus, dokud se hráč nezeptá jinak (např. místo dalšího počtu požádá o slovní popis).
- Čistá varianta ponechá jméno, osobnost, název světa a aktuální otázku. Nečte žádnou další paměť. Protokol neposílá kanonická fakta ani dlouhodobou paměť jako samostatná pole; uložené repliky jsou součástí společného okna. Vynechají se **jen z jednoho požadavku modelu**, ne z rozhraní ani z databáze. Pro další dotaz se zase použije autorizované okno serveru.
- Nejvýš dvě sekvenční volání, společný limit 20 s a maximálně 128 výstupních tokenů (80 + 48) pouze u podezřelého okna. Ostatní dotazy mají původní jedno volání do 128 tokenů. Neprobíhá další inference na pozadí. Při dalším opakování, stále nevhodné číselné odpovědi, neplatném výstupu či vyčerpání času se použije stávající idle. Ollama dál používá schéma; llama.cpp nadále používá existující /v1/chat/completions a stejnou přísnou validaci.
- Se zapnutým --diagnostics se vypíše důvod dialogue_recovered nebo dialogue_recovery_…, nikdy otázky, odpovědi, paměť ani token. Bez změny pohybu, cílů, legend, veřejného chatu, souhlasu, oprávnění nebo párování.

## Bezpečné vyzkoušení a návrat

V izolovaném prostředí lze položit jednu konkrétní slovní otázku (např. „Popiš noční oblohu nad Echo.“). Pokud okno splní podmínky, most jednorázově zkusí čistý kontext automaticky. V tomto PR není ruční tlačítko resetu. **Pro řešení cyklu nevypínej souhlas s pamětí ani nemaž historii:** server na takovou žádost trvale odstraňuje uloženou paměť. Restart Ollamy není zapotřebí a sám uložené okno nezmění.

Změna je pouze v AI Bridge. Po schválení aktualizuj spouštěný skript, u skriptu zabaleného do image vytvoř nový image a restartuj pouze kontejner mostu. Zachovej stávající state soubor a konfiguraci poskytovatele, nevystavuj jeho port do sítě. Server, databáze ani protokol se nemigrují; párovací kód se nerotuje. Verzi spuštěného produkčního obrazu jsem neověřoval. Oprava vyžaduje nový skript a protokol v2/v3 (režim --legacy dialog nepoužívá).

## Ověření

- [Deterministické testy mostu](../bridge/tests/test_dialogue_recovery.py) pokrývají číselné i slovní smyčky, potvrzení, zachování kontextu, izolaci, timeout a zrušení. Obě provider větve ověřeny; llama.cpp simulovaným API, nikoli skutečnou inferencí.
- [Test CLI s reálným světem a PostgreSQL](../e2e/test_dialogue_recovery.py) ověřuje, že původní záznamy zůstávají nezměněné a druhý účet nedostává historii prvního. HTTP odpovědi modelu jsou v tomto testu simulované.
- Samostatný skutečný model: Ollama 0.40.14, Gemma 3 1B (gemma3:1b), CPU bez GPU. Syntetická data, seed 42 jen v testu. Před opravou na „Popiš noční oblohu nad Echo.“ model vrátil „... 365.“ (15 výstupních tokenů). S opravou prvních 15 tokenů dalo totéž, druhých 30 dalo „Noční obloha je plná stříbrných mraků a jemných světel.“ (~4,1 s na zahřátém testovacím stroji; samostatný studený běh 11,0 s; neměří výkon HP). Korektnost všech odpovědí malého modelu to nezaručuje.

    python bridge/smoke_dialogue_recovery.py --model-url http://127.0.0.1:11434 --model gemma3:1b
