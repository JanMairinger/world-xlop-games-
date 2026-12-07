# Přechod z 0.2.1 na 0.3.0 a návrat

## Záloha a zkouška obnovy

Použij **tentýž** adresář a Compose projekt, stejný svazek a konfiguraci
.env, VPN/IPAM override a adresu světa. Zachovej externí soubor bridge.json
s původním vlastníkem, oprávněním 0600 a adresářem 0700. Zapiš si přesný
commit 0.2.1 (git rev-parse HEAD), ověř název projektu (docker compose ps)
a zastav pouze Bridge, ne Ollamu. V příkazech níže používej případné
původní parametry -p, --env-file a -f.

Příkazy pro soukromý PostgreSQL dump jsou v
[postupu 0.2.1](UPDATE-0.2.1.md#příprava-a-aktualizace). Nestačí seznam
obsahu dumpu: ve **zcela odděleném testovacím** projektu s PostgreSQL 17
vytvoř novou databázi a ověř obnovu, například (názvy a cesty uprav):

```bash
umask 077
docker compose -p xlop-world-restore --env-file .env.restore exec -T db \
  createdb -U xlop xlop_restore
docker compose -p xlop-world-restore --env-file .env.restore exec -T db \
  pg_restore -U xlop --exit-on-error -d xlop_restore < "$DUMP"
```

Obnovenou DB neotvírej veřejnosti; dump může nést profily i soukromou
paměť. Ve stagingu ověř identitu světa, zkušební přihlášení, platné
párování a vzorek posledních záznamů. Na živou databázi obnovu bez
samostatného rozhodnutí nepouštěj.

## Aktualizace původního projektu

1. Načti a ověř schválenou revizi 0.3.0. Nedělej reset --hard, nepřepisuj
   místní override, .env ani svazky. Přepni zdrojový checkout na tuto revizi.
2. V existujícím projektu sestav a aktualizuj **jen** web a API:
   ```sh
   docker compose build api web
   docker compose up -d --no-deps --wait api web
   ```
3. API při startu transakčně přidá tabulky xlop_imagination_* a indexy
   (IF NOT EXISTS). Tabulky účtů ani párování nemění. Ověř /health,
   přihlášení, správný svět a původní polohu. Pro schvalování nastav místní
   [pověření správce](HALLUCINATION-ENGINE.md#zřízení-správce-a-volitelných-rolí).
4. Na zařízení s Ollamou upgraduj Bridge na stejnou revizi. Ponech stejný
   soubor párování a konfiguraci sítě/URL; neruš platné párování kvůli
   upgradu. Starý Bridge dál funguje pro pohyb/chat, ale nový rozhovor a
   návrhy vyžadují v2. Nezapínej neomezené restartování kontejneru Bridge.
   [Spuštění a diagnostika](../bridge/README.md).
5. V testovacím účtu zkus povolený rozhovor a vyžádej sen. Host vidí veřejný
   neověřený návrh; schválení zkus pouze pověřeným účtem. Ověř výmaz paměti
   a také hru bez modelu, včetně skriptovaného dialogu.

## Návrat a omezení

Přepni zpět na přesný zaznamenaný commit 0.2.1, sestav api web a spusť
docker compose up -d --no-deps --wait api web v témže projektu. **Neprováděj
down -v, neresetuj databázi ani nekopíruj starší dump přes novější data.**
Starý kód nové tabulky ignoruje; samy se nesmažou. Účty a dosud platné
párování fungují dál. Model se starým serverem pracuje v režimu v1, případně
spusť Bridge s --legacy. Rozpracovaná fronta ani dočasná paměť se neobnoví.
Při návratu nejsou nové rozhovory/kniha dostupné, a tedy ani jejich mazání
přes UI; požadavky na výmaz obsluž v 0.3.0 před návratem nebo provozně podle
zásad práce s DB. Obnovu staré zálohy používej jen při poškození nebo ztrátě
a po ověření dat v oddělené instanci.
