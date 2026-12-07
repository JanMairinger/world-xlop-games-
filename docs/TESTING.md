# Ověření XLOP WORLD

Z kořene repozitáře:

```sh
python3.12 -m venv .venv
. .venv/bin/activate
pip install -r backend/requirements-dev.txt
PYTHONPATH=backend python -m pytest -q backend

(cd client && npm ci && npm run build)
```

[Akceptační scénáře](../e2e/README.md) startují dva **oddělené** Chromium kontexty, z toho jeden jako dotykový telefon. Testují hru přes skutečný WebSocket, ne přes simulované odpovědi. Test restartu vyžaduje samostatnou instanci testovacího serveru a nemá se nikdy spouštět na produkci.

```sh
# Po vytvoření lokální .env podle README:
docker compose up --build -d --wait
pip install -r e2e/requirements.txt
python -m playwright install chromium
XLOP_E2E_RESTART="docker compose restart api" python -m unittest discover -s e2e -v
```

CI provádí samostatnou kontrolu sestavy a sestaví totožný izolovaný Compose. Jako artefakt ukládá snímky z desktopu a mobilu, při chybě také diagnostické Compose logy. Stav konkrétního běhu ověř v pull requestu; absence výsledku neznamená zelené CI.

## Záznam ověření prototypu

- `PYTHONPATH=backend XLOP_TEST_DATABASE_URL=postgresql://xlop@127.0.0.1:54847/postgres python -m pytest -q backend/tests` v čistém prostředí s testovacím PostgreSQL 17: **15 prošlo**. Adresu nahraď vlastní jednorázovou databází; test po sobě uklízí vložené záznamy; testovací tabulky ponechá.
- `cd client && npm ci && npm run build`: kontrola TypeScriptu i produkční sestavení prošly. `npm audit`: bez hlášených zranitelností v ověřeném lockfile.
- `python -m unittest discover -s e2e -v` s dočasným lokálním Nginx/FastAPI/PostgreSQL 17 a aktivním `XLOP_E2E_RESTART`: **4 prošly**. Pokryto: dvě nezávislé relace (desktop 1440 × 960 a emulovaný dotykový mobil 390 × 844), viditelný pohyb a chat, cedule a dialog, ztráta a návrat připojení, zakázané kroky a limity chatu, obnovení po restartu API. Mimo prohlížeč ověřeno i obnovení téže pozice po restartu databáze a API.
- `docker compose config --quiet`: konfigurace prošla validací. Docker daemon v místním testovacím prostředí není k dispozici; celý kontejnerový průchod má ověřit CI. Neproběhlo produkční nasazení ani zátěžový test.

## Profily a BYOAI (0.2.0)

```sh
# DATABASE_URL pro běh hry; XLOP_TEST_DATABASE_URL pro jednorázovou testovací DB.
PYTHONPATH=backend XLOP_TEST_DATABASE_URL='<URL jednorázové PostgreSQL>' python -m pytest -q backend/tests
python -m pip install -r bridge/requirements.txt
PYTHONPATH=bridge python -m unittest discover -s bridge/tests -v
XLOP_E2E_RESTART="docker compose restart api" XLOP_E2E_SECOND_URL=http://127.0.0.1:4181 \
  python -m unittest discover -s e2e -v
```

Druhá instance musí mít vlastní Compose projekt a svazek (viz [návod](FEDERATION.md)).
Pokrytí zahrnuje dvě souběžné přihlášené osoby i dva společníky, oddělení účtů a světů,
jednorázové párování, odvolání a opakování požadavku, limity, odmítnutí nepovolených
výstupů, pokračování lidské hry při pomalém modelu, chat jako text, návrat po restartu
a mobilní profil. Ověřený běh 0.2.0 viz pull request. CI provádí i sestavení z restriktivního
checkoutu, nezávislé kontejnery obou světů a ukládá snímky. Snímky neobsahují párovací kód.

Ollama a kompatibilní llama.cpp jsou implementované adaptéry. Akceptace používá mock;
výstup skutečného modelu ani chování fyzického Termuxu tím nejsou ověřené.
