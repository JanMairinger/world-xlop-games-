# Retro 3D Adventure: Gemma Village

> Historický popis prototypu. Navazující rozšíření popisuje [Echo v Open World 3D](OPEN-WORLD-3D.md).

Experimentální fáze A, nikoli vydání 0.8.0. Otevři Gemma Village, vstup do světa a zvol **3D Adventure (experimentální)**. V režimu celé obrazovky má stejná volba zkratku **3D**, návrat tlačítkem **2D**. Po načtení stránky je výchozí původní 2D Classic.

- **PC:** WASD chodí a úkročí vzhledem ke směru pohledu, šipky nahoru/dolů jdou vpřed/vzad, šipky doleva/doprava se rozhlížejí. Kliknutím do pohledu požádáš o zachycení myši. Když ho prohlížeč odmítne, táhni levým tlačítkem nebo použij šipky. **E** spustí dostupnou akci; **Esc** uvolní myš. **PgUp/PgDn** rozhlížejí nahoru/dolů a **Home** vrátí pohled do roviny. V nabídce **Více** je nastavení grafiky.
- **Mobil a tablet:** doporučená je celá obrazovka na šířku, vlevo joystick s původním tempem chůze, v pravé polovině táhni prstem do stran, nahoru nebo dolů pro rozhlížení. Tlačítko akce, mapa, batoh a chat zůstávají na stejném místě jako v 2D režimu celé obrazovky.
- **Nízká** grafika používá nejvýše 640 × 360 a 30 FPS, **Normální** nejvýše 960 × 540 a 60 FPS. Na dotykovém zařízení je výchozí Nízká. Vyšší hustota displeje buffer nezvětšuje. Ve statickém záběru nejsou požadované další snímky.
- Za severní či jinou branou do oblasti mimo Gemma Village pokračuješ ve 2D na **stejné serverové pozici**. 3D není druhý svět. Sledování jiné postavy používá 2D. Zámek myši, fullscreen a orientace závisí na prohlížeči; při chybě nebo ztrátě WebGL se obnoví 2D.

## Jak spolu režimy fungují

Změna je čistě klientská. Obě zobrazení čtou stejný stav a používají jedno spojení, jednu relaci a původní serverové kroky a oprávnění. 3D pouze převádí směr ke kameře na jeden světový kardinální směr. Rozhlížení neposílá žádný příkaz. Poloha kamery je vyhlazené zobrazení potvrzených pozic, nikoliv zdroj pravdy. Při ztrátě fokusu, spojení, dotyku či otevření panelu se ovládání zastaví.

Místo nové závislosti používá prototyp vlastní malý modul **WebGL 1**. Nepotřebuje WebGL 2, Three.js, žádný obsah z CDN ani nový balíček/licenci. Kód rendereru, dlaždice a dekorace jsou původní; postavy, cedule a značky vycházejí ze stávající pixelové grafiky XLOP WORLD. Neobsahuje kód, mapy ani grafiku z komerčních her. Jedna textura 256 × 128, jedna neměnná dávka vesnice, druhá dávka nanejvýš 24/48 nejbližších postav. Bez stínů, animovaného světla a následného zpracování. Stanoviště na existujících dlaždicích zdi jsou dekorace, ne nové persistentní budovy. Během 3D stojí Phaserův vykreslovací cyklus. Po vypnutí se použije původní canvas a aktuální pozice; GPU objekty nového rendereru se zruší. Nenačítá ani nevykresluje neobjevený terén mimo vesnici.

Renderování probíhá u hráče, ne na serveru. Databáze, AI Bridge, účty, párování, inventář a historie zůstaly beze změny. V běžném CI dodává AI tah testovací Bridge. V samostatném lokálním testu dodala rozhodnutí skutečná Gemma 3 1B přes CPU Ollamu 0.40.14: do 9,48 s od zapnutí autonomie se její první pozorovaný krok propsal na shodnou dlaždici v obou režimech. Nejde o měření rychlosti inference na HP. Ověření fyzického Samsungu SM-A236B, jeho spotřeby, stabilních 30 FPS a integrované grafiky staršího PC je stále otevřené. Fáze B má přijít až po kontrole prototypu.

## Testy a návrat

- `cd client && npm test && npm run build` — mapování směru, hranice, limity rozlišení, TypeScript a produkční build.
- Stejný izolovaný Docker Compose a syntetický svět jako u [Mobile Game Mode](MOBILE-GAME-MODE.md). `python -m unittest discover -s e2e -p test_retro_adventure.py -v` používá Chromium, reálný Nginx/Uvicorn/PostgreSQL a SwiftShader. Bez produkce.
- Dvě relace (2D/3D), sdílený pohyb hráče a AI, veřejný chat, cedule, opakované přepínání se stejným spojením, hranice, mobilní gesto dvěma prsty, zrušení držení, režimy kvality a návrat po ztrátě WebGL. Na fyzickém telefonu zkus otočení, souběžný pohyb a rozhlížení, otevření chatu a návrat přes bránu.
- Návrat pro hráče: **2D Classic**, bez resetu. Návrat sestavení po schváleném nasazení: vrať předchozí obraz klienta z #24; API ani data se nevracejí, protože tento návrh nemění schéma ani protokol.

[PC 1280 × 720](retro-adventure/desktop.png) · [Mobil 844 × 390, emulovaný dotyk, DPR 2](retro-adventure/mobile.png).

## Měření

Chromium headless 151 se softwarovým WebGL SwiftShader na cloudovém Xeonu Platinum 8573C. Jeden izolovaný server, jeden klient, stejných 24 potvrzených kroků ve vesnici v obou zobrazeních. Délka jednoho vzorku 4,2–5,5 s.

| Okno a režim | Kresby/s | Interval kresby medián / p95 | Hlavní vlákno karty (CDP) | JS heap | Odezva kroku medián / p95 |
|---|---:|---:|---:|---:|---:|
| 844 × 390, 2D | 58,6 | 16,7 / 21,7 ms | 9,8 % | 7,28 MiB | 17,8 / 68,1 ms |
| 844 × 390, 3D Nízká | 22,4 | 33,4 / 84,1 ms | 9,5 % | 6,53 MiB | 12,0 / 28,3 ms |
| 1280 × 720, 2D | 48,5 | 16,7 / 21,1 ms | 27,2 % | 7,17 MiB | 17,2 / 25,3 ms |
| 1280 × 720, 3D Normální | 38,8 | 16,7 / 82,0 ms | 4,6 % | 6,38 MiB | 13,1 / 25,5 ms |

3D v pauze mezi kroky záměrně nekreslí, proto průměr i p95 zahrnují mezery bez změny obrazu. Medián intervalů odpovídal zvolenému limitu; tento test nedokazuje stabilních 30 FPS při souvislém pohybu na fyzickém telefonu. Zaznamenáno přesně 24 WS kroků v každém vzorku, nula při pouhém rozhlížení v E2E. API při vzorkování 0,09–0,18 CPU sekundy a 50,1–50,7 MiB RSS, bez tvrzení o rozdílu mezi režimy. 3D ve vzorku dvě kreslicí dávky, 7 938 vrcholů, jediná textura 256 × 128 (128 KiB RGBA) a buffer 640 × 296 nebo 960 × 540. CPU karty nezahrnuje všechna vlákna SwiftShaderu; JS heap není celková RAM. Baterie, HP a fyzické GPU neměřeny.

[Surová data měření](retro-adventure/benchmark.json). Opakování: s izolovaným testovacím světem spusť `python client/tests/retro_benchmark.py`. Pro nepovinný test skutečného modelu nastav `XLOP_E2E_RETRO_OLLAMA_URL` na loopback Ollamu s předem dostupným `gemma3:1b` a spusť `python -m unittest discover -s e2e -p test_retro_live_gemma.py -v`.
