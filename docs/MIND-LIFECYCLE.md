# Životní cyklus Gemmy pod kontrolou serveru (#41)

Při zapnutém režimu volí model pouze **konkrétní povolenou činnost**, nikoli to,
zda bude postava odpočívat. Server nabídne dosažitelné návštěvy, případně
povolenou legendu či existující volitelné stavění. Když není žádná legální
nabídka nebo model nedodá platný návrh, postava technicky počká do další
omezené možnosti. Není to odpočinek, nevystaví ji to riziku a nevytvoří to
zápis o činnosti, která se nestala. Model nikdy neiniciuje nový rozhovor.

- Při únavě alespoň **70/100** server přechází do regenerace mezi dokončenými
  kroky nebo činnostmi, nikoli uprostřed pohybu. Už vybranou trasu uloží a po
  odpočinku ji znovu prověří; neodskakuje ani nepřemisťuje postavu.
- Regenerace končí až při únavě nejvýše **20/100**. Server vyhodnocuje únavu
  po nanejvýš 45sekundových úsecích; samotná regenerace model nevolá. Jedna
  dokončená regenerace má nejvýše jeden faktický záznam o jejím zahájení,
  nikoli další nový odpočinek každých 45 s. Rozhovor vyžádaný hráčem má
  nadále přednost; jde o samostatnou akci s existujícím souhlasem.
- Pauza a odpojení mají přednost. Potřeby ani pohyb se offline nedohánějí,
  přes restart přežije fáze regenerace i ověřená trasa. Hodnoty potřeby se
  mění původní mechanikou ověřených činností a skutečného aktivního času.
- V profilu majitele jsou fáze **Aktivita**, **Odpočinek** nebo
  **Čeká na dostupnou činnost**, únava, prahy a existující údaje o cíli.
  Nejde o skutečné pocity, předpověď volby modelu ani zveřejnění údajů.

## Izolovaný test a návrat

Funkce není výchozím nastavením zapnutá. Ve vyhrazeném testovacím Compose
projektu nastav `WORLD_MIND_ENABLED=1` i `WORLD_MIND_LIFECYCLE=1`. Zůstává
nutný souhlas vlastníka společníka s autonomií. Použij aktuální Bridge, který
podporuje `xlop.mind.v1`. Dřívější Mind Bridge dostane tutéž platnou nabídku
bez pasivních cílů a server ji ověřuje; výhodou nového je neutrální stručný
prompt a posun pořadí pouze v aktivních kolech bez preferovaného cíle.
Starší Bridge bez podpory potřeb nadále používá svůj původní režim a fázi
regenerace neřídí.

Přibyl pouze jeden příznak v původní, volitelné tabulce potřeb. Odstranění
ani převod historie, účtů či párování nejsou nutné. Pro návrat vypni
`WORLD_MIND_LIFECYCLE` v konfiguraci a restartuj API; ostatní funkce Mind
zůstanou dostupné. Zálohuj před případnou schválenou aktualizací. Předchozí
API sloupec ignoruje; s tabulkou ani svazkem nic nemaž.

## Opakování měření

`e2e/lifecycle_live.py` vyžaduje výslovný testovací příznak, loopback Ollama
a API, prázdnou PostgreSQL a nový syntetický profil. Start na 69/100 slouží
k dosažení několika úplných přechodů v rozumném čase; neurčuje místo ani
nevynucuje odpověď modelu. Spuštění samostatně pro každý testovací svět:

```sh
XLOP_EMPTY_MIND_FIXTURE=1 XLOP_MIND_TEST_DSN=postgresql://…@127.0.0.1/fixture \
XLOP_E2E_URL=http://127.0.0.1:4187 XLOP_E2E_OLLAMA_URL=http://127.0.0.1:11434 \
PYTHONPATH=backend:bridge python e2e/lifecycle_live.py 1
```

Porovnej první a další nabídku, čas obnovy a počet volání. Skript průběžně
ověřuje profil a skutečnou kroniku a nepřipojuje žádný hráčský WebSocket.
