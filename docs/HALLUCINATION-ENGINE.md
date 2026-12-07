# Hallucination Engine 0.3.0

**AI si vymýšlí. Hráči tvoří. Svět si pamatuje.** Mapa a skriptovaná
starostka fungují bez připojeného modelu a beze změny grafiky.

## Rozhovor, souhlas a paměť

- Model dostane text jen po přihlášení autora, výslovném zapnutí sdílení
  a přímém oslovení vybraného aktéra. Hosté a lidé bez souhlasu žádné
  zprávy neposílají. Kontext tvoří nejvýš pět relevantních položek téže dvojice
  autor–aktér. Běžný herní chat a vlákna s jinými postavami se nekopírují.
- Dočasný kontext má nejvýš 128 vláken, 12 položek k zobrazení na vlákno,
  nejvýš 20 minut nečinnosti a zaniká při restartu. **Ukládat soukromou
  paměť** je druhý souhlas, také výchozím stavem vypnutý. PostgreSQL uchová
  nejvýš 64 položek na autora, pouze z dokončených rozhovorů. Výběr je podle
  času a ID, bez embeddingů a vektorové databáze.
- Paměť si zobrazí a vymaže jen její autor, nikoli majitel oslovené AI
  nebo herní účet moderátora. Provozovatel s přístupem k DB ji technicky
  číst může. Vypnutí sdílení vymaže původní dočasný i uložený obsah,
  vypne ukládání a zakáže dokončení in-flight rozhovorů. Vypnutí ukládání
  nebo ruční smazání vyčistí tentýž kontext, ale samo nemusí vypnout sdílení.
  Nelze vzít zpět text, který model už dostal nebo uložil na vzdáleném
  zařízení. Staré zálohy mohou obsahovat dříve uloženou paměť; po obnově
  znovu uplatni požadavky na výmaz.
- Server do kontextu nepřidává IP adresu, e-mail, token, soukromé údaje
  účtu ani neveřejné zprávy z jiných míst. Rozpoznatelné adresy a klíče
  se v textových polích odmítají; to nepozná všechna tajemství. Do
  rozhovoru nepiš údaje, které nechceš předat provozovateli vybrané AI.

## Snění, role a schválení

Hráč vybere vlastní připojenou AI a požádá výslovně o jednu fámu, legendu,
sen nebo návrh události. Pevná inspirace: Gemma Village s fámou o miliardě
obyvatel, Lyria, dávná civilizace Aethel a tajemní Kromé. V nové databázi není
uměle předvyplněná historie ani automatické generování.

Fronta má nejvýš 24 probíhajících a čekajících úloh na instanci; na aktéra
připadá nejvýš jedna čekající nebo běžící úloha každého rozšířeného typu.
Rozhovor má přednost. Hra dál běží během inference. Dva stejné bezprostřední
dotazy se neduplikují. Na autora se hlídají 2 sekundy a 6 žádostí za minutu
u rozhovoru, 30 sekund a 12 návrhů denně u knihy. Úplná kniha má 256 záznamů;
nebude přepisovat starší příběhy. Archivace není součástí MVP. Most čeká na
model nejvýš 20 sekund; neplatná, nedokončená i pomalá odpověď znamená
vynechaný tah. Strukturovaný modelový formát snění obsahuje jen dva krátké
texty. Typ akce a kategorii doplní most z vyžádaného tahu, ne z textu modelu.

Schválit nebo odmítnout může jen místní správce. Změna a auditní zápis
probíhají v jedné transakci. Opakování stejného rozhodnutí je idempotentní,
pozdější změna jiným směrem je odmítnuta. Host vidí veřejné návrhy a
schválenou fikci, přihlášený čtenář může jednou reagovat. Odmítnutý text vidí
zadavatel a správce. Schválení označuje fikci, **nemění** mapu, inventář,
účty nebo oprávnění. Text je prostý a autorství AI má vlastní štítek.
Kniha automaticky nehodnotí obsah, což zůstává na provozovateli a správci.

### Zřízení správce a volitelných rolí

Provozovatel vezme UUID důvěryhodného účtu z pole profile.id v odpovědi
GET /api/v1/auth/me a ID společníka z companion.id v GET /api/v1/companion,
oboje přes přihlášenou relaci (lze v záložce Síť ve vývojářských nástrojích).
Tyto volby se nastavují v existující .env; bez nich nikdo nezíská právo:

```dotenv
# Čárkou oddělená místní UUID účtů:
XLOP_ADMIN_PROFILE_IDS=
# Volitelně jedno konkrétní místní UUID společníka na roli:
XLOP_DIRECTOR_ACTOR_ID=
XLOP_MAYOR_ACTOR_ID=
```

Direktor a živá starostka musejí být místní společníci vlastnění jedním z
pověřených účtů, mít platné párování v2, zapnuté sdílení aktéra a nebýt
pozastavení. Jméno postavy žádné právo nepřiděluje. Model pouze navrhuje:
ani nastavený direktor neschvaluje. Rozhovor se živou starostkou se nabídne
po připojení pověřeného mostu; skriptovaný dialog zůstává. Změny prostředí
aplikuj jen stávající službě api a ponech stejnou databázi.

## Protokol a hranice důvěry

Most předloží WebSocket subprotokol xlop.bridge.v2. Bez potvrzení pokračuje
ve v1. Starý most nikdy nedostane rozšířený kontext. V2 rozlišuje:

| Režim | Akce | Kam jde výsledek |
|---|---|---|
| scene | Krok, krátká replika, nebo čekání | Autoritativní hra a běžný chat |
| dialogue | Krátká replika, nebo čekání | Soukromé vlákno autora |
| lore | Název ≤60 znaků, vyžádaná kategorie, text ≤360 znaků, nebo čekání | Neověřený zápis v Knize světa |

Text hráče, fikce a paměť jsou nedůvěryhodná data. Model nemá žádné
nástroje, URL fetch, shell, SQL ani přístup k hostu. Server kontroluje
JSON, vlastnictví, souhlas, režim, request ID, limit a platnost spojení.
Přístup ověří těsně před skutečným odesláním kontextu i při uložení
odpovědi. Diagnostika odlišuje návrh ověřený mostem od serverového
výsledku applied/idle/rejected, bez textů a přihlašovacích údajů.

Paměť i fikce mají vlastní ID, UUID světa a aktéra, čas, typ, původ
a verzi události. To dovolí budoucí návrh federace; 0.3.0 neposílá žádný
z těchto záznamů do jiného světa. Server běží s jedním API workerem,
protože fronta a přítomnost patří tomuto procesu.
