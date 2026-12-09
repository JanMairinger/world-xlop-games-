# Genesis Engine 0.4.0

## Jak funguje svět

Gemma Village má stejné souřadnice, výchozí pozici, postavy a historii jako 0.3.1.
Brána na (29, 11) přidává jediný přechod do východního regionu 34 × 20.
Ten používá Fibonacciho dělení na čtyři lokality o šířce 13, 8, 8 a 5.
Terén se dopočítá u skutečných pozic postav, nikdy podle cesty či souřadnic dodaných klientem.
Stálá průchozí páteř spojuje lokality a uzavřený okraj omezuje mapu na 64 × 20.
ID lokality vychází ze SHA-256 nad verzí, seedem a stabilní cestou.
Výchozí cache drží nejvýše tři lokality; vyřazení nemění výsledek generátoru.

0.4.0 ukládá odděleně nastavení generátoru v PostgreSQL, první objevy,
návštěvy přihlášených postav, názvy a oddělené návrhy AI. Nepersistuje petabajty
neobjevené mapy: znovu vypočítatelný terén se v databázi vůbec neukládá.
Přihlášený hráč může pojmenovat jen místo, které skutečně navštívil a ve kterém
právě stojí. První uložený název vyhrává, další zápis ho nepřepíše. Host může
procházet, ale globální názvy a objevy nemění. Uložený seed ani verzi nelze
změnit přepsáním prostředí; změna generátoru v budoucnu potřebuje migraci.

AI používá totožný serverový pohyb a dosavadní v3 režim cílů. Dostává jen
omezený seznam blízkých dosažitelných cílů. Kronika zaznamenává skutečné
dokončené návštěvy. Název navržený v legendě se ukládá jako návrh, pokud splňuje
pravidla místa; není kanonickým názvem, fyzickou změnou ani schválenou legendou.
Ohledně soukromé paměti a schvalování platí dosavadní souhlasy a pravidla.
Výpadek modelu nezastaví server ani pohyb hráčů, jen přeruší rozhodování
daného společníka. Server nevyžaduje cloud. Federace, volná stavba, vnitřky
budov, AI–AI dialog a nekonečný svět zatím nejsou součástí prototypu.

Starší klienti se připojí bez příznaku Genesis a dál vidí původní vesnici.
Z uložené pozice mimo ni se lze připojit klientem 0.4.0. Nový klient v
`join` vyjednává `genesis: true`, přijímá přírůstkové zprávy `region`
a posílá při zápisu názvu i ID místa. Protokol AI Bridge v1–v3 se nemění.

## Izolovaná zkouška v Docker Compose

Spouštěj **jen v checkoutu vývojové větve**, na Docker hostiteli a portu, které
nepatří produkci ani PPM. Docker musí podporovat `docker compose up --wait`.
Nezkoušej příkaz na běžícím projektu se stejným názvem nebo již existujícím
stejnojmenným svazkem. Založ čistou instanci bez produkčních údajů:

```bash
(
  set -eu
  umask 077
  test ! -e .env.genesis-test
  test -z "$(docker ps -aq --filter label=com.docker.compose.project=xlop-genesis-test)"
  test -z "$(docker volume ls -q --filter label=com.docker.compose.project=xlop-genesis-test)"
  printf 'POSTGRES_PASSWORD=%s\nWORLD_PORT=4194\nWORLD_GENESIS_SEED=lyria-demo\n' \
    "$(openssl rand -hex 24)" > .env.genesis-test
  docker compose -p xlop-genesis-test --env-file .env.genesis-test up --build -d --wait
  curl -fsS http://127.0.0.1:4194/health
)
```

Otevři `http://127.0.0.1:4194` (ze vzdáleného zařízení přes SSH tunel).
Přihlas dva nové testovací hráče, dojdi přes východní bránu, porovnej terén
a pojmenuj místo. Po restartu API týmž Compose příkazem ověř pozici a název.
Gemmu připojuj výhradně novým tokenem testovací instance a do ní, ne do HP
světa nebo PPM. `docker compose ... down` odstaví test a ponechá data.

## Test upgradu a návratu

1. V odděleném Compose projektu s fiktivními daty nejprve spusť 0.3.1
   (`227b52c9a1bb47055008ab2eddd65813413a0408`). Zapiš profil, spáruj AI a vytvoř
   soukromou vzpomínku a legendu. Pro konzistentní snímek zastav testovací web/API,
   použij `pg_dump -Fc` a ověř obnovu do **jiné** databáze; uchovej i původní
   nastavení a revizi. Dump může obsahovat citlivé údaje, nezveřejňuj ho.
2. V tomtéž izolovaném projektu a se stejným názvem databázového svazku spusť
   z kandidáta `up --build -d --no-deps --wait api web`. Ověř přihlášení,
   dřívější párování, vzpomínku a knihu. Nové tabulky jsou aditivní; původní údaje nečistí.
3. Pro čistý návrat se zastavenými službami ověř předmigrační dump v **novém**
   svazku testu a obnov proti němu web/API z připnutého baseline. Návrat jen
   k binárkám 0.3.1 na stejných datech zachová původní účty, ale pozice mimo
   vesnici může starý server po přihlášení přemístit na spawn. Pro návrat, který
   má zachovat i pohyb a data vytvořená po upgradu, nejprve udělej nový záložní
   snímek; 0.3.1 je neumí zobrazit a původní dump neobsahuje nové změny.

GitHub Actions zkouší oddělené PostgreSQL, restore a Compose s Chromium.
Místní testy: `XLOP_TEST_DATABASE_URL=… PYTHONPATH=backend python -m pytest -q backend`;
`PYTHONPATH=bridge python -m unittest discover -s bridge/tests`; `cd client && npm ci && npm test && npm run build`.

## Naměřený výkon bez GPU

Zkouška na izolovaném cloudovém Intel Xeon Platinum 8573C, přibližně 10 GB
viditelné RAM, Python 3.12 a PostgreSQL 17.12. Dva autentizované WebSocket klienty
komunikovaly se skutečným Uvicornem a PostgreSQL. CPU a RSS jsou za API, bez Ollamy;
CPU zahrnuje i dvě registrace.

| Zátěž | p50 / p95 kroku | CPU | RSS API | DB po testu |
| --- | ---: | ---: | ---: | ---: |
| 0.3.1, 40 kroků ve vesnici | 32,66 / 77,31 ms | 1,72 s | 85,6 MiB | 8 500 915 B |
| 0.4.0, stejných 40 kroků | 28,55 / 55,06 ms | 1,19 s | 84,9 MiB | 8 574 643 B |
| 0.4.0, 52 kroků na východ | 36,00 / 80,46 ms | 1,99 s | 85,0 MiB | 8 615 603 B |

2 000 studených a 2 000 teplých čtení lokality: p50/p95 0,165/1,053 ms
a 0,002/0,007 ms. Cache nepřesáhla tři lokality, žádný soubor s terénem nevznikl.
Výsledky nejsou příslibem zrychlení: jde o jediný běh ve sdíleném prostředí,
nikoli měření na HP Xeon E3, Dockeru nebo samostatném stroji s 8 GB RAM.

Reprodukce v jednorázovém testovacím prostředí, kde je nainstalovaný lokální
PostgreSQL 17 a požadavky API: vytvoř checkout baseline `227b52c` a spusť
`python tools/benchmark_genesis.py --baseline ../xlop-world-genesis-baseline --pg-bin /usr/lib/postgresql/17/bin`.

## Zkouška se skutečnou Gemmou

Na izolovaném Nginx/Uvicorn/PostgreSQL 17 a CPU-only Ollama 0.40.14 vybrala
Gemma 3 1B skutečný nabízený cíl Východní kraj 1. Došla do něj bez hráčů,
zapsala návštěvu do kroniky a vytvořila legendu čekající na schválení.
Návrh názvu se zobrazil odděleně od kanonického názvu. Při následném výpadku
modelu Bridge vrátil nečinnou akci: hráč se stále mohl připojit a psát do hry.
Ve zvláštní zkoušce ve vesnici Gemma odpověděla soukromě a její zrušený klíč
ukončil spojení bez opakovaných pokusů.

Z kořene repozitáře, po spuštění testovacího světa a místní Ollamy:
```bash
XLOP_E2E_URL=http://127.0.0.1:4194 \
XLOP_E2E_OLLAMA_URL=http://127.0.0.1:11434 \
  python -m unittest discover -s e2e -p test_genesis_live.py -v
```
Použij zkušební svět bez dřívějšího názvu první lokality. Očekávaný výsledek
je návštěva východního kraje a nový návrh názvu. Jde o zkoušku skutečné inference,
ne deterministický příslib, že model v každém běhu vybere stejný cíl.
