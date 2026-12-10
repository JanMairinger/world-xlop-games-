# Herní režim na celou obrazovku

Po vstupu do světa stiskni **⛶ Celá obrazovka** nad mapou.

- **Mobil a tablet:** otoč zařízení na šířku, pokud se neotočí samo. Vlevo přidrž nebo táhni virtuální joystick, vpravo stiskni kontextovou akci. Je-li v dosahu víc možností, otevře se jejich nabídka. Nic se nesbírá automaticky.
- **PC:** pohyb přes **WASD** nebo **šipky**; klikej myší na mapu a nabídky. **E** spustí dostupnou kontextovou akci.
- **Mapa**, **Batoh** a **Chat** používají stejné ovládací prvky jako běžné zobrazení. **Více** otvírá profil, hráče, rozhovory AI, knihu světa, návrat kamery a místní volby. Značky bran zůstávají na mapě.
- Režim ukončíš křížkem, tlačítkem Zpět nebo na PC klávesou **Esc**. Pokud je otevřený panel či dialog, Escape ho nejdřív zavře, pokud ho prohlížeč nepoužije přímo k ukončení fullscreen.

Přepnutí nemění postavu, pozici ani spojení. Prohlížeč může odmítnout fullscreen nebo zámek orientace (např. Safari na iPhonu nebo vložený prohlížeč). Pak zůstává režim v prostoru dostupném stránce; lišty prohlížeče nemusí zmizet. Aplikace nepřetáčí stránku pomocí CSS. Fyzický Samsung/Chrome a iOS nejsou pokryté emulací.

## Technické poznámky

Režim rozšiřuje stávající Phaser canvas, nikoli novou scénu nebo druhou relaci. Renderovací buffer používá logické CSS pixely, nikoli násobek hustoty displeje. Celé pixely, původní dlaždice a stávající detekce objeveného území zůstávají zachované. Klávesnice i joystick používají jediný původní časovač a stejný serverový protokol. Při ztrátě prstu, fokusu, spojení nebo při otevření panelu se pohyb zastaví bez opětovného spuštění po návratu.

PR je dočasně založený na #21 kvůli viditelným branám. Neobsahuje autonomní výstavbu z #22 ani změny serveru, protokolu, databáze nebo čísla verze.

## Ověření

Testy přes produkční build na izolovaném Nginx/Uvicorn/PostgreSQL 17 a Chromium. Stávající CI job spouští i `e2e/test_game_mode.py`. Jeho testovací svět má syntetický seed a identitu, aby severní osada nebyla náhodnou podmínkou testu. Před případným vydáním ověř na fyzickém Samsungu/Chrome: vstup v portrétu, otočení, souběžný joystick a akci, otevření klávesnice v chatu a návrat tlačítkem Zpět.

- [Mobilní krajina 844 × 390](game-mode/mobile-landscape.png)
- [PC 1280 × 720, otevřený inventář a označená brána](game-mode/desktop-inventory.png)

### Měření v klidu

Chromium headless 151 na cloudovém Xeonu Platinum 8573C, čtyřsekundové okno po zahřátí, stejný svět ve standardním a herním režimu:

| Okno | Snímkové callbacky/s, běžný → herní | Čas hlavního vlákna, běžný → herní | JS heap, běžný → herní | Jeden RGBA buffer |
|---|---:|---:|---:|---:|
| 844 × 390, emulovaný dotyk | 60,0 → 59,8 | 6,2 % → 7,6 % | 5,8 → 5,9 MiB | 0,79 → 1,26 MiB |
| 1280 × 720, PC | 60,0 → 58,8 | 11,3 % → 16,6 % | 5,7 → 5,9 MiB | 1,90 → 3,52 MiB |

Hodnoty hlavního vlákna jsou podle Chromium CDP TaskDuration; nejde o celkovou spotřebu CPU a RAM prohlížeče ani měření na HP či fyzickém telefonu. P95 intervalu callbacků byl v herním režimu 16,7 ms v obou případech. Větší vykreslovací plocha má svou cenu; test nezavádí výkonový limit do CI. Opakování: s běžícím izolovaným testovacím světem spusť `python client/tests/game_mode_metrics.py` (stejné `XLOP_E2E_URL` a Playwright jako u E2E).
