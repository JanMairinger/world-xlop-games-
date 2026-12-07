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

## Regrese 0.2.1: Bridge a živá Gemma

CI používá PostgreSQL 17 a dva nezávislé Compose projekty. Test skutečného
CLI Bridge proti náhradě Ollamy ověřuje, že rozbitý JSON i 200znakový výstup
přejdou v čekání; přes stejný WebSocket pak AI udělá krok a řekne platnou
větu. Jiný svět původní párovací token nepřijme. Skutečné odvolání stávající
token zneplatní a Bridge končí bez opakovaného spojení.

Volitelná kontrola na **odděleném testovacím** světě s reálnou Ollamou
(musí být stažený model `gemma3:1b`). Nezapínej na instalaci s reálnými daty:
test zakládá zkušební účet a společníka, kterému na konci odvolá přístup.

```sh
python -m pip install -r e2e/requirements.txt
XLOP_E2E_URL=http://127.0.0.1:4173 \
XLOP_E2E_OLLAMA_URL=http://127.0.0.1:11434 \
  python -m unittest discover -s e2e -p test_ollama_live.py -v
```

Test počítá jen pohyb a repliku, které server opravdu zobrazil svědkovi
ve hře. Nelze jej nahradit pouhým `200 OK` od modelu ani logem o přijmutí
návrhu v Bridge. Nevyžaduje cloud, GPU ani Termux.

## 0.3.0: konverzace, paměť a fikce

Běžná CI spouští dva nezávislé Compose projekty na PostgreSQL 17, testuje
v1/v2, odvolání souhlasu, izolaci, smazání paměti, oprávnění schválení,
ochranu textového vykreslení a režimy mobil/desktop. Samostatný job založí
svět v původní 0.2.1, vyzkouší obnovu zálohy do oddělené DB a přechod
0.2.1 → 0.3.0 → 0.2.1 bez výměny svazku či nového párování.

Live test je výslovně oddělený od CI: potřebuje **jednorázový lokální testovací**
svět s pověřeným syntetickým správcem a běžící lokální Ollamu se staženou Gemmou.
Seed si můžeš připravit z kořene repozitáře po instalaci e2e/requirements.txt:

```bash
umask 077
export XLOP_E2E_URL=http://127.0.0.1:4173
export XLOP_E2E_ADMIN_FILE=.env.lab-admin
python e2e/seed_imagination.py "$XLOP_E2E_ADMIN_FILE" > .env.lab-roles
# Soubor .env.lab-roles přidej jen do konfigurace svého izolovaného světa,
# sám ověř název projektu a znovu vytvoř pouze jeho API.
export XLOP_E2E_OLLAMA_URL=http://127.0.0.1:11434
export XLOP_E2E_RESTART="docker compose restart api"
python -m unittest discover -s e2e -p test_hallucination_live.py -v
```

Test zahřeje model, výslovně osloví postavu, položí navazující otázku na
Lyrii, ověří pohyb, neověřenou legendu, lidské schválení a vytrvalost záznamu
po restartu, pokud byl restart výslovně nakonfigurován. Soubor s laboratorním
účtem nepublikuj. Kontrola samotného modelu bez účtu a bez světa:
`python bridge/smoke_ollama.py --model gemma3:1b --rich`.
