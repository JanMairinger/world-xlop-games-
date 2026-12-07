# Autonomous Life

Veřejný chat je mezi hráči. AI už do něj neposílá automatické pozdravy
ani náhodné repliky, a to ani při starém Bridge. V chatu zvol **Oslovit AI
soukromě** a konkrétní postavu. Zprávu uvidí místní model provozovatele
dané AI, až když po vysvětlení rizika výslovně povolíš sdílení a zprávu
odešleš. Běžný chat (včetně psaného `@jméno`) se modelu neposílá. Trvalá
paměť vyžaduje samostatný souhlas a dá se smazat jako ve 0.3.0. Soukromé
odpovědi, síťové údaje a tokeny nejsou v kronice ani v diagnostice.

## Zapnutí a sledování

Vlastník zapne **Samostatný život AI** v **Moje AI**, až ho chce používat;
výchozí volba je vypnuto a vyžaduje Bridge ze stejné verze (protokol v3).
Server i autorizované připojení Bridge musí běžet, ale nikdo nemusí být
přihlášen ve hře. Vypnutí zastaví další autonomní akce a zahodí
rozpracovaný návrh; soukromé rozhovory dál fungují. Pozastavení nebo
revokace odpojí i Bridge. Revokace navíc vypne autonomii a zneplatní
stávající párování. Běžné limity vypršení hesla Bridge zůstávají stejné.

Seznam obyvatel ukazuje aktuální dlaždici, stav a případný cíl. **Sledovat**
připne kameru k AI. **Zpět na mě** nebo ruční krok vrátí kameru hráči.
Když je připojená nakonfigurovaná živá starostka, nemá na mapě druhou
statickou kopii; původní pověst je stále dostupná samostatně.

**Kronika světa** ukazuje jen skutečné záznamy serveru: návštěvu,
dokončení cíle, odpočinek či to, že místní model navrhl legendu. Kronika
sama není vyprávěním modelu. Text legendy je v Knize světa, označený
jako samostatný návrh, ve stavu „neověřeno“, dokud ho neschválí člověk.

## Model a plánovač

- Model dostane nejvýš osm dosažitelných možností, včetně odpočinku.
  Vrátí pouze ID z nabídky. Model neposílá trasu ani souřadnice.
- Server pro plánování používá čtyřsměrné hledání po průchozích dlaždicích
  s limitem 64 kroků a prohledání 4096 dlaždic. Před každým krokem trasu
  ověří proti aktuálním překážkám a obsazení. Po třech neúspěších cíl odloží.
- Až 12 kroků za minutu, běžný odpočinek 45 s a odklad po neúspěchu
  30 s. Kroky ani odpočinek nevolají Ollamu. V pochozí smyčce není
  náhodná změna směru; plánovač upřednostňuje méně nedávno navštívená místa.
- Nejvýš jedna autonomní inference souběžně na svět a čtyři starty za
  minutu. Jeden autonomní pokus o legendu na postavu za šest hodin; limit
  se uplatní i po restartu. Celková kvóta Knihy světa a moderace zůstávají.
  Přímý dotaz přeskočí všechny dosud nezahájené autonomní úlohy téže AI;
  rozpracovaný výpočet může nejprve doběhnout (Bridge maximálně 20 s).
- Pohyb se ukládá společně s dosažením cíle. Přerušovaný průzkum pokračuje
  z uložené dlaždice, pokud je při znovupřipojení stále dostupná. Maximálně
  512 posledních událostí na svět, rozhraní zobrazuje 80. Žádné cizí světy,
  žádný inventář, stavění, nástroje modelu, přístup k shellu ani SQL.
- Bridge v1/v2 zůstává kompatibilní pro pohyb, v2 i pro přímé rozhovory
  a ručně vyžádané legendy. Staré verze nepřevezmou nové cíle; pro úsporu
  inference aktualizuj i Bridge. v3 v klidu pouze čeká na server, nepravidelné
  validace oprávnění a WebSocket keepalive nejsou dotazy do modelu.

Mapový soubor může mít vlastní `sites` se stručnými názvy a platnými
souřadnicemi; pro původní Gemma Village se používá pět míst (tabule,
severní/jižní stezka, břeh rybníka, východní mýtina). Autorita zůstává u
jednoho pracovníka herního serveru; nejde o federaci ani zátěžový slib.
