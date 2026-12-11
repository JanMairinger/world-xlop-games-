# Autonomní volba bez zvýhodnění odpočinku · Issue #38

Na produkčním snímku byl vidět vybraný odpočinek při nulové únavě. Jediný snímek
neukazuje četnost, nabídku ani důvod volby. Na starém Bridge však byla položka
`rest` soustavně první, pokyn ji zvlášť jmenoval a při dalším kole se navíc
slovo odpočinek vracelo jako popis poslední činnosti. Dostupnost skutečné cesty
je samostatná otázka: žádný Bridge nedoplní cíl, který plánovač nenabídl.

## Co se mění

- Jen lokální Bridge v režimu cíle s platným `xlop.mind.v1` kontextem. V nabídce
  se po každém kole posune první položka o jedno místo. Při stejné nabídce
  má každá možnost jednou každou pozici; u proměnlivých seznamů to není
  záruka rovnoměrného rozdělení akcí. Pořadí textu i Ollama enumu je stejné.
- Jedna krátká česká instrukce posílá všech pět hodnot stejným způsobem bez
  zvláštního příkladu pro odpočinek nebo průzkum. Poslední činnost se
  nekopíruje do tohoto promptu: server ji pořád eviduje, UI ukazuje a
  poslední návštěvy nadále používá plánovač. Identita, historie a soukromý
  dialog se nemění.
- Odpočinek i nečinnost zůstávají dostupné podle stávající nabídky, i při
  únavě 0 a zvědavosti 100. Platná opakovaná volba se vždy předá beze změny;
  žádný reroll, umělé navýšení potřeb, penalizace ani nucená aktivita.
- Beze změny serveru, protokolu, DB, párování, teploty, limitu času/tokenů
  nebo frekvence kol; jedna inference na rozhodnutí. Llama.cpp používá stejný
  prompt a stejnou validaci jako předtím, bez požadavku na nový formát API.
- Volitelné lokální `--diagnostics` vypisuje pořadí kategorií a kumulativní
  počet výběrů kategorie (návštěvy jsou `visit`), odděleně od výsledku
  serveru. Bez cílů podle interních dynamických ID, místních názvů, skóre,
  obsahu promptu, tokenů či hráčských dat. Uložený svět nic nového nezapisuje.

## Opakování experimentu

Použij pouze vlastní izolovaný loopback test a dvě prázdné PostgreSQL databáze.
Na obou instancích kandidátního serveru nastav `WORLD_MIND_ENABLED=1` a stejný
testovací seed; každé instanci a DB vyhraď samostatný port/log. Baseline Bridge
pořiď přes `git show 255fa1d:bridge/xlop_bridge.py > /tmp/bridge-baseline.py`.
Připrav lokální CPU Ollama 0.40.14 s `gemma3:1b`, žádný cloud, kontext 2048,
jedna souběžná inference. Python vyžaduje backend, Bridge a e2e requirements.

- `XLOP_EMPTY_MIND_FIXTURE=1 XLOP_E2E_URL=http://127.0.0.1:PORT XLOP_MIND_TEST_DSN=… XLOP_E2E_OLLAMA_URL=http://127.0.0.1:11434 PYTHONPATH=backend:bridge python e2e/mind_choice_live.py baseline /tmp/bridge-baseline.py 12`.
  Pro druhou instanci nahraď `baseline /tmp/bridge-baseline.py` za
  `candidate bridge/xlop_bridge.py`. Skript používá běžný čas hry, žádné
  hráčské WebSockety, skutečné volání modelu a zápisy v PostgreSQL. Výchozí
  stav je syntetický, na základě veřejně popsaného případu; jednotlivá kola
  mají shodnou sadu seedů, další vývoj skóre a trasy se už přirozeně liší.
- `XLOP_E2E_OLLAMA_URL=http://127.0.0.1:11434 PYTHONPATH=backend:bridge python e2e/mind_choice_ablation.py /tmp/bridge-baseline.py`.
  Samostatná kontrolovaná matice se stejnou nabídkou v každém stavu; mění
  pořadí, formulaci a poslední činnost samostatně. Varianta bez cesty
  obsahuje pouze dvě pasivní možnosti. Dílčí výsledky z matice nejsou
  hodinovým měřením přirozeného života ani produkční telemetrií.

Nasazení není součástí tohoto PR. Pro návrat po případném schváleném nasazení
stačí předešlý obraz/skript Bridge a stejný párovací stav; migrace se nedělá.
