# Dream Engine A1 — první hratelné Snění v Echo (#50)

Snění je protipól předem napsané výpravy s přejmenovanými postavami. Gemma 4 E2B navrhuje název, biome, souvislou tříčástovou legendu, druhy a uspořádání míst, tři odlišné svědky, runy, pořadí klíče a závěr. Kompilátor A1 umí jednu rodinu hádanek se třemi stopami a pořadím run. Nový návrh mění i fyzickou cestu, typy přilehlých staveb a tvar průchodu, nejen text. Nelze ještě navrhovat libovolnou herní mechaniku.

## Hratelný řez

- Od cedule v Gemma Village (13, 10) otevři **Snění**. Jediný výslovný průchod vede do vnějšího přístupu ke hradu; k návratu vede původní průchod snu. Průchod nemění starou mapu.
- Navštiv tři místa a mluv s duchem, vílou a zvířetem. Vzpomínky svědků jsou součástí autorské legendy; nápis získaný u každé návštěvy signalizuje začátek, zlom nebo konec. Právě nápisy poskytují ověřitelný klíč, i kdyby si model ve volném textu protiřečil. Neodemkneš dveře jen tvrzením v chatu.
- U brány vlož tři znaky ve správném pořadí a projdi dovnitř. Dojdi k závěru. Paměť Echo si uchová rozsvícení pamětního místa; správné řešení i dokončení zůstávají **pro každého hráče zvlášť**. Když se host vrátí se stejnou relací, naváže; nový host není původní hráč.
- V chatu použij **Nápověda**, **Konkrétněji**, **Řešení**, nebo příkazy `/napoveda`, `/napoveda dal`, `/napoveda reseni`. Zpráva se vrací jen tazateli a nepřeposílá se běžnému Bridge ani do veřejného chatu. Výchozí úroveň vychází z pozice a chybějících stop. Po všech stopách lze na výslovnou žádost přečíst řešení. Ověřená nápověda vždy funguje bez Ollamy. Je-li dostupná pro tuto akci, Gemma vybírá mezi ověřenými možnostmi, nepíše závaznou herní logiku ani libovolný návod. Klient rozlišuje výběr modelu a nápovědu serveru.
- Hrad zabírá část 64 × 64 polí nad čtyřmi propojenými oblastmi (16 × 16 m v měřítku Echo). Jsou tu skutečné obchozí cesty, svědci, zdi, průchozí nádvoří a brána kontrolovaná serverem. Věže a výška terénu jsou **stylizovaná grafika**, ne výšková fyzika nebo patra jeskyně. Rozlehlé zámky, hory, systémy jeskyní a další druhy dobrodružství jsou navazující fáze, nikoli výsledek A1.

## Hranice a trvalé uložení

Jeden neměnný blueprint na svět a jeho rastrový otisk SHA-256. Čtveřice oblastí patří do současného limitu růstu a nesmí obsahovat žádnou už vygenerovanou oblast, starou bránu ani východ mimo hranice planety. Autor nesmí zadat souřadnice, skript, změnit inventář ani pravidla průchodu. Ještě před publikací kompilátor ověří dosažitelnost všech stop se zavřenou branou, nemožnost obejít bránu a průchod k závěru i zpátky po otevření. Data světa vzniknou v jedné transakci. Původní seed, regiony, účty, identita Gemmy a párování zůstávají. Běžný systém osad nesmí stavět přes autorská místa.

Postup ukládá server pod identitou připojeného hráče; řešení neposílá klientovi běžným stavovým paketem. Legacy klienti si stávající schopnosti vyjednávají samostatně. Pro zobrazení Snění přijde jen krátký stav, terén se načítá po původních 8 × 8 blocích a zachovává omezení 32 GPU bufferů a dva uploady za snímek. Nové značky/nápisy nemění kolize. Quest ani GPU snímek nespouštějí generování.

## Izolovaně: skutečná Gemma 4 (bez instalace nebo přepnutí modelu)

Na stroji, kde už je model nainstalovaný, a proti **oddělenému nebo nevyužitému** místnímu Ollama rozhraní:

```sh
umask 077
PLAN="$(mktemp /tmp/dream-blueprint.XXXXXX.json)"
python3 tools/dream_smoke.py --model gemma4:e2b --url http://127.0.0.1:11434 --seed echo-dream-a1 > "$PLAN" &&
  test -s "$PLAN" && printf 'Ověřený blueprint: %s\n' "$PLAN"
```

Smoke požádá o jediný strukturovaný výstup s `think:false`, do 1 152 predikčních tokenů, 3 072 kontextových tokenů, dvě CPU vlákna, pevný timeout 180 s. Metriky zapisuje na stderr, validovaný JSON na stdout. Nepáruje AI ani nečte databázi, historii nebo údaje hráčů. Pokud návrh neprojde, výstup je prázdný: žádný falešný „vygenerovaný“ hrad. Nestahuje model.

Výsledek je možné připojit **jen** k nové testovací kompozici s vlastní databází (jiný projekt, jiný port), jako soubor pouze pro čtení přístupný UID 10001, například `/tmp/echo-blueprint.json` uvnitř API kontejneru. V testovací kompozici nastav `WORLD_DREAM_ENABLED=1` a `WORLD_DREAM_BLUEPRINT_PATH=/tmp/echo-blueprint.json`. Evidence importu se označí jako `operator_blueprint`, nikoliv nová inference za běhu. Zaznamenej si výstup smoke samostatně, protože import neověřuje, kdo obsah napsal.

Přímo běžící API může místo souboru při spuštění připravit nejvýš **jednu** úlohu na pozadí s `WORLD_DREAM_ENABLED=1` a `WORLD_DREAM_OLLAMA_URL=http://127.0.0.1:PORT` ve *svém* síťovém prostoru. Úloha má výhradní světový zámek jen pro autorství, nikoliv pro pohyb; během inference nedrží herní ani transakční zámek. Při nepřítomnosti/neúspěchu modelu se hraje běžné Echo dál. Bez automatických opakování. Přímý autor nezačíná, pokud už je připojený Bridge nebo je pro World DNA nastavený stejný endpoint. Nepoužívej produkční endpoint pro souběžné testy. Volitelné `WORLD_DREAM_HINT_OLLAMA_URL` patří **oddělenému lokálnímu** inference endpointu, pokud už běží společníci. Max. jeden výběr nápovědy za 20 s na svět, 4 s a 12 výstupních tokenů; při limitu ihned odpovídá server. Žádná uživatelská věta, identifikátor či tajemství se modelu neposílá.

## Testy a návrat

- `PYTHONPATH=backend python -m pytest -q backend/tests/test_dream_blueprint.py backend/tests/test_dream_state.py`; pro perzistenci použij oddělené `XLOP_TEST_DATABASE_URL`.
- Workflow používá vlastní Compose/PostgreSQL 17 a výslovný simulovaný Ollama endpoint v localhostu kontejneru (nikoliv skutečná Gemma). E2E je opt-in: `XLOP_E2E_DREAM=1`, URL pouze lokální a `XLOP_E2E_RESTART` musí restartovat **jen tuto testovací** API službu. Snímky a profil jsou v artefaktech GitHub Actions. Fyzický Samsung a skutečná Gemma 4 vyžadují zvláštní ověření.
- Výchozí `WORLD_DREAM_ENABLED=0` nevytváří obsah. Nastavením na 0 se zastaví nové autorství; vydaná místa se úmyslně načítají dál, aby se žádný hráč neztratil. Před návratem ke starému binárnímu sestavení vrať všechny zúčastněné do Gemma Village a ověř, že v daném Dream obdélníku nejsou uložené pozice. Starý server nezná novou geometrii. Nedělej automatický downgrade databáze; bezpečnější je ponechat kompatibilní server bez authoringu a 2D klienta se schopností Snění. Obnova z předpublikační zálohy je samostatný provozní krok a ztratila by následné změny; není součástí této práce.

## Zaznamenané důkazy A1

[Snímky: přístup](dream-engine/mock-approach.webp) · [runy u brány](dream-engine/mock-puzzle.webp) · [uvnitř hradu](dream-engine/mock-finale.webp). Jde o hru v Chromium se syntetickým scénářem z testovacího Ollama endpointu, ne o svět napsaný skutečnou Gemmou 4. WebGL běžel přes SwiftShader; není to měření fyzického telefonu ani HP.

[Příprava a publikace na cloudovém Xeonu 8573C](dream-engine/mock-startup.json): jedna simulovaná HTTP odpověď, příprava 24 ms a publikace čtyř oblastí 40 ms v jediném vzorku. Uložený blueprint měl 1 312 bajtů (bez režie tabulek); RSS API po startu přibližně 51 MiB, rodičovský proces PostgreSQL přibližně 25 MiB. Čísla nezahrnují inference a nevyjadřují celkovou paměť všech PostgreSQL procesů. Samostatný PostgreSQL test během čekání na autorství úspěšně vytvoří běžný kraj: hra nemusí čekat na model.

Ve vývojovém prostředí byl dostupný jen starší model Gemma 3 1B. Diagnostické pokusy nevytvořily publikovatelný blueprint; nic z nich nebylo použito v herním testu. Skutečné autorství Gemmy 4 E2B zůstává otevřenou bránou před schválením.
