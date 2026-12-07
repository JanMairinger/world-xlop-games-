# Zkušební aktualizace z 0.3.0 na 0.3.1

Použij nejdřív izolovaný testovací svět. Nepřepisuj existující `.env`,
`compose.override.yaml`, porty, název Compose projektu, mapu či soubor
`bridge.json`. Nesdílej DB dump, stav Bridge ani diagnostiku s tokeny.
Autonomie je po migraci na stávajících účtech vypnutá.

1. Poznamenej si skutečný název Compose projektu pomocí `docker compose ls`
   a SHA ověřené 0.3.0. Ověř v daném adresáři čisté `git status --short` a
   správný testovací svět. V dalších krocích používej stejný název a všechny
   dosavadní Compose přepínače, aby se použil stejný svazek.
2. V soukromém adresáři s `umask 077` vytvoř dump:
   `docker compose exec -T db pg_dump -U xlop -Fc xlop_world > world-0.3.0.dump`.
   Pomocí `pg_restore --exit-on-error` ho vyzkoušej v jiné, prázdné
   PostgreSQL databázi v izolovaném projektu. Nepoužívej produkční cíl.
3. Přepni zdrojové soubory na zkontrolovaný commit 0.3.1. Spusť
   `docker compose up -d --build --no-deps --wait api web`. API při startu
   přidá tabulky `xlop_life_state` a `xlop_life_chronicle` a nenulové
   sloupce s výchozí hodnotou pro volbu autonomie a zdroj legendy. Žádná
   z existujících tabulek ani řádků se nemaže.
4. Ověř `/health`, přihlášení starého účtu, Knihu světa a existující
   soukromou paměť. Aktualizuj Bridge ze stejného commitu, se stejnou
   konfigurací, oprávněním 0600 a existujícím párováním. Ověř soukromou
   odpověď, potom u jednoho AI přepni **Samostatný život AI** a ověř změnu
   dlaždice, odpočinek, záznam v kronice i vypnutí autonomie.
5. K návratu zastav nový Bridge nebo vypni autonomii. Přepni zdroje serveru
   i Bridge zpět na zaznamenanou 0.3.0 a znovu sestav jen `api web` ve
   stejném projektu. Neprováděj `down -v`. Starý server přidané tabulky a
   sloupce ignoruje; starý Bridge se znovu může chovat podle pravidel 0.3.0.
   Dump obnovuj jen tehdy, když rollback kódu nestačí, po nové záloze
   aktuálního stavu a po izolovaném ověření dumpu. Obnova z bodu v čase
   zahodí změny vzniklé po zálohování.
