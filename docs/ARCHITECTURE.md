# Architektura XLOP WORLD

```text
Prohlížeč / Phaser + TypeScript
        │ HTTP + WebSocket, jedna adresa (loopback)
Nginx web:8080
        │ FastAPI /ws + /health, neveřejný kontejner
Autoritativní herní server
        │ privátní síť a klientská role Postgres
PostgreSQL 17 / vlastní svazek
```

**Autorita serveru.** Klient posílá pouze požadovaný krok ve čtyřech směrech. Server si sám čte souřadnice, měří interval mezi přijatými kroky, kontroluje hranice, vodu a stromy, uloží povolenou pozici a rozešle aktuální hráče. Klient vykreslí až autoritativní stav; zahlazuje pouze animaci. Snímky přítomnosti jsou malé a posílají se jedním procesem; tentýž server neškáluj na více workerů bez koordinace přítomnosti. Neprováděli jsme zátěžový test.

**Hosté a chat.** Každý panel používá samostatné hostovské spojení. Token pro obnovu relace patří jen hráči a nešíří se jako součást seznamu hráčů. Validace jména, zprávy, formátu a četnosti je na serveru. Klient zobrazuje zprávy jako prostý text, nikoli HTML. Odpojení odstraní hráče ze seznamu přítomných, ne z uložených dat. Při ztrátě tokenu vznikne nový host.

**Testovací infrastruktura.** Vně kontejnerů je dostupný jen web na `127.0.0.1:4173`. API je na síti web/API a na interní síti API/DB; PostgreSQL nemá publikovaný port. Compose má healthcheck a paměťové limity. Nginx předává `/ws` s HTTP Upgrade, `/health` vede na API a nereportuje zdraví při nedostupné databázi. Po zapnutí veřejného nasazení by teprve následovalo TLS, přihlášení či moderace, limity na proxy, záloha a zátěžový test; nic z toho tento návrh nenasazuje.

## Místní AI

Most běží u hráčova modelu a sám se připojuje ke světu. Herní server nikdy
nevolá URL hráče ani nenahlíží do jeho zařízení. Hra dál funguje bez AI.
Most v2 přidává výslovně oslovené rozhovory a vyžádané návrhy do Knihy světa.
V1 zachovává jen stávající pohyb a chat. [Protokol, souhlas a lokální správa fikce](HALLUCINATION-ENGINE.md).

## Roadmapa

- **0.1.0:** Gemma Village, základní avatar, hosté, pohyb, chat, jeden skriptovaný rozhovor.
- **0.2.0:** účty a hráčův lokální společník, první bezpečný protokol, [nezávislé světy](FEDERATION.md).
- **0.2.1:** stejné světy a protokol v1; [opravený lokální Bridge a chybové stavy](UPDATE-0.2.1.md).
- **0.3.0:** Hallucination Engine, volitelná živá starostka a správce světa, schvalovaná fikce.
- **0.4.0:** kreslení, zdroje, výroba a stavění.
- **0.5.0:** první opt-in federace dvou světů. **0.6.0:** přenosná identita a bezpečné cestování se souhlasem cíle.
- Později komunitní servery. Návrh domény `world.xlop.cz` není požadavek na změnu DNS.

## Úpravy mapy a lokální vývoj

Mapa i dlaždice jsou původní: mapu tvoří mřížka v `shared/world.json`, dlaždice a postavy se kreslí v `client/src/art.ts`. Po úpravě mapy znovu spusť testy průchodnosti; hranice `#`, strom `T` a voda `~` blokují krok. Tráva `.` a cesta `=` jsou průchozí.

```sh
docker compose up --build --wait               # plný průchod lokálně
docker compose up --build -d web --wait        # přestavba klienta po změně
docker compose up --build -d api --wait        # přestavba serveru po změně
```

Při samostatném vývoji bez kontejneru nainstaluj `backend/requirements-dev.txt`, nastav `DATABASE_URL` na jednorázovou lokální PostgreSQL a spusť z kořene `PYTHONPATH=backend python -m uvicorn world.app:app --host 127.0.0.1 --port 8000`. Z `client/` spusť `npm ci && npm run dev -- --host 127.0.0.1`; Vite na portu 5173 přepošle `/ws` a `/health` na místní API. Drž se loopbacku.
