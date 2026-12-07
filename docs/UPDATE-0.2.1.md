# Aktualizace existujícího světa 0.2.0 → 0.2.1

Jde o opravu stávající instalace. **Nemění se schéma databáze ani formát
lokálního párování.** Ponech stejný adresář, jméno Compose projektu (zejména
pokud používáš `-p`), původní `.env`, Compose override, síť/VPN, adresu světa
a svazek `world_data`. Zachovej i původní soubor Bridge `bridge.json`
(oprávnění 0600; adresář 0700, stejný vlastník jako proces).
Platné párování není nutné obnovovat. Postup nejprve ověř na testovacím světě.

## Příprava a aktualizace

1. V adresáři **existující** instalace ověř `git status --short`, ověř běžící
   projekt pomocí `docker compose ps` a ulož výstup `git rev-parse HEAD` pro návrat.
   Nepřepisuj nesledované lokální soubory. V příkazech níže používej stejné
   parametry `-p` / `--env-file` jako dosud.
2. Vypni automatické spouštění starého Bridge. U samostatného kontejneru
   nejdřív ověř jeho jméno, pak `docker update --restart=no JMENO_MOSTU`
   a `docker stop JMENO_MOSTU`. Zastav jen společníka, ne Ollamu ani databázi.
   U procesu v popředí použij Ctrl+C.
3. Pořiď soukromou zálohu; obsahuje citlivá data. V Bash (s funkcí `set -e`
   nebo s kontrolou návratové hodnoty každého příkazu):
   ```bash
   umask 077
   B="$HOME/xlop-world-backups"
   install -d -m 700 "$B"
   PART=$(mktemp "$B/world-0.2.0-XXXXXXXX.dump.part")
   if docker compose exec -T db pg_dump -U xlop -Fc xlop_world > "$PART" &&
      test -s "$PART" &&
      docker compose exec -T db pg_restore -l < "$PART" >/dev/null; then
     mv -- "$PART" "${PART%.part}"
   else
     printf 'Záloha neprošla kontrolou, neaktualizuj.\n' >&2
   fi
   ```
   Kontrola TOC nenahrazuje zkoušku obnovy. Ulož také bezpečnou místní kopii
   `.env`, override a (odděleně) párovacího souboru; nic nevkládej do Gitu ani chatu.
4. Až máš schválenou revizi 0.2.1, načti ji přes `git fetch origin` a
   přepni existující checkout na konkrétní ověřený commit. Na stávajícím projektu
   sestav jen web a API: `docker compose build api web`, poté
   `docker compose up -d --no-deps --wait api web`. Aplikace se krátce odpojí;
   databáze dál běží. Neprováděj `down -v`, reset konfigurace ani nové nasazení
   do jiného Compose projektu.
5. Bridge aktualizuj ze stejné revize. Pro přímý běh nainstaluj požadavky
   `python -m pip install -r bridge/requirements.txt` do existujícího venv.
   Pokud běží jako vlastní kontejner, sestav stejný obraz z nové verze skriptu
   a znovu použij **stejný bind mount párovacího souboru/adresáře, UID,
   adresu světa a místní spojení k Ollamě**. Nový obraz pojmenuj např.
   `xlop-world-bridge:0.2.1`, původní si nech pro případ návratu.
   Spouštěj s `--restart=no` (Compose `restart: "no"`); krátké výpadky
   sám řeší Bridge. Pro dvojici verzi aktualizuj server i most.
6. Ověř `/health` na **stávajícím** lokálním portu, přihlášení do
   známého účtu a platné párování. Pár minut sleduj pozici a repliku AI ve
   světě (např. současně s `--diagnostics`); případný krok/chat musí být
   skutečně vidět ve hře. Bez zásahu do hry lze otestovat nejprve
   `python bridge/smoke_ollama.py --model gemma3:1b` proti již běžící Ollamě.

## Co znamená ukončení

| Signál | Význam a další krok |
|---|---|
| WS 4403 (případně HTTP 403 při úvodním připojení) | Zkontroluj pauzu, sdílení a platnost přístupu. Znovu páruj jen při vypršení nebo odvolání. Bridge se sám neopakuje; návratový kód 3. |
| WS 4400 / 1008 | Neplatný paket nebo pravidla starého serveru. Zkontroluj verze, token automaticky nemaž. Bridge se sám neopakuje; návratový kód 4. |
| HTTP 409 | Stejný společník už má aktivní Bridge; zastav duplicitní proces. Nespouštěj znovu párování. |
| HTTP 503 / WS 1013 / krátký výpadek sítě | Bridge opakuje spojení s rostoucí prodlevou, nejdéle do expirace přístupu. |
| `invalid_json`, `model_truncated`, `invalid_chat`, `model_timeout` | Jeden tah se změnil na čekání; další tah proběhne přes stejné spojení. |

## Návrat

Zastav most 0.2.1, přepni checkout na zaznamenanou revizi 0.2.0,
zopakuj `docker compose build api web` a `docker compose up -d --no-deps --wait api web`
ve stejném projektu. Zachovej databázi a platná párování. Prostý návrat
verze nevyžaduje obnovu dat; obnovu použij jen při skutečném poškození nebo
ztrátě a teprve po ověření zálohy v oddělené instanci. Při návratu ke
starému mostu hrozí původní chyba; nech jej vypnutý nebo použij opravený
most s limitem 140 znaků a zapnutou diagnostikou.
