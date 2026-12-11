# Vertikální rozhlížení v XLOP WORLD

- **Mobil a tablet:** v 3D táhni v pravé polovině obrazu. Prst nahoru zvedne pohled, prst dolů ho sklopí. Levým palcem můžeš současně chodit joystickem.
- **PC:** rozhlížej se myší se zachyceným kurzorem nebo tažením při zamítnutém zámku. **PgUp/PgDn** mění výšku pohledu, **Home** ho srovná. **Více → Srovnat pohled** funguje na každém zařízení. Reset nemění směr do stran.
- Úhel je omezený na ±85°, aby se kamera nepřevrátila. Chůze zůstává na zemi, směr kroku určuje jen horizontální orientace. Po přepnutí z 2D startuje 3D vodorovně, stejně jako dřív; rozhlížení neposílá žádné herní příkazy.

## Provedení

Stejný WebGL 1, stejné textury, dvě vykreslovací dávky ve vzorku, stejná omezení 30/60 FPS a rozlišení. Projekce otočí dvojici výška/hloubka ještě před ořezem a mlhou, bez naklánění do stran. Postavy zůstávají svislé. Otáčení pohledu mění shaderové parametry, samo nevyvolá přegenerování geometrie ani nahrání vrcholů na GPU. Přepnutí 2D/3D, bezpečný návrat po ztrátě WebGL, protokol i databáze jsou beze změny. Fáze B ani nové výtvarné efekty nejsou součástí.

## Testy

`cd client && npm test && npm run build` ověřuje mimo jiné vodorovnou a obě nakloněné orientace, mapování blízké/vzdálené roviny a konečnou projekci. `python -m unittest discover -s e2e -p test_retro_pitch.py -v` použije izolovaný Nginx/Uvicorn/PostgreSQL 17 a Chromium. Kontroluje vertikální a diagonální drag, samostatný joystick i rozhlížení opačným prstem, ±85°, reset, zakázání pohledu při psaní, zachované souřadnice, nulové WS akce a nulové uploady geometrie pouze při rozhlížení. Chromium také skutečně získá zámek kurzoru; pro jeho uzamčenou vstupní cestu test dodá relativní událost, protože headless CDP posílá absolutní souřadnice.

Skutečný Samsung, Safari a fyzické GPU ještě nejsou ověřené. Pro jistotu zkus na Samsungu tah přímo nahoru a dolů nejdřív vestoje a potom současně s joystickem.

| Pohled | Mobil 844 × 390, emulovaný dotyk | PC 1280 × 720 |
| --- | --- | --- |
| Nebe | [Mobil](retro-pitch/mobile-sky.png) | [PC](retro-pitch/desktop-sky.png) |
| Horizont | [Mobil](retro-pitch/mobile-horizon.png) | [PC](retro-pitch/desktop-horizon.png) |
| Zem | [Mobil](retro-pitch/mobile-ground.png) | [PC](retro-pitch/desktop-ground.png) |

## Výkon

Chromium 151 se softwarovým SwiftShaderem na cloudovém Xeonu Platinum 8573C. Stejná trasa, 24 potvrzených kroků, před změnou → po změně. Kamera při této trase zůstala v rovině; samostatný test pro rozhlížení ověřil nulové uploady geometrie.

| Okno, režim | Medián intervalu | P95 intervalu | Podíl času hlavního vlákna Chromium |
| --- | ---: | ---: | ---: |
| 844 × 390, 3D Nízká | 33,4 → 33,3 ms | 67,7 → 67,5 ms | 6,4 → 3,9 % |
| 1280 × 720, 3D Normální | 16,6 → 16,7 ms | 67,4 → 67,7 ms | 11,0 → 6,8 % |

3D kreslí na vyžádání, takže p95 zahrnuje i úmyslné pauzy mezi kroky. Podíl hlavního vlákna nezahrnuje celý prohlížeč ani všechna vlákna rendereru. Výsledky nejsou měřením na fyzickém Samsungu a negarantují jeho FPS. Počty serverových kroků se nezměnily. [Surová data](retro-pitch/benchmark.json). K opakování proti izolované instalaci lze použít `python client/tests/retro_benchmark.py`.
