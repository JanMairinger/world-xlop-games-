# Echo v Open World 3D (#48)

Vyber **3D Adventure** nebo ve fullscreen režimu **3D**. Přechody v Gemma Village, původních krajích Genesis, oblastech Evolution i v podepsaném pomezí nechávají zapnuté 3D. Vracet se dá původními vratnými branami. Volbou **2D** se vrátíš na stejnou pozici; 2D zůstává výchozí. Sledování cizí postavy v atlasu nadále používá 2D.

Ovládání zůstává stejné: PC používá WASD, šipky, myš, PgUp/PgDn a Home; na mobilu na šířku zůstává joystick vlevo, akce vpravo a rozhlížení tažením v pravé polovině obrazu. Posun kamery vychází jen z potvrzené pozice. Souřadnicově nesousední brány přeskočí okamžitě, kamera neprolétá překážkami ani mezerou mezi nimi. Režimy grafiky **Nízká** (do 640 × 360, 30 FPS) a **Normální** (do 960 × 540, 60 FPS) zachovávají stávající limity.

## Co vykresluje klient

- Jediné spojení, žádný nový požadavek při renderování, nové schéma nebo další poskytovatel AI. 3D užívá stejná ověřená data dlaždic jako 2D, včetně stávajícího limitu 24 paketů v klientovi. Čtyři původní Genesis pásy dostávají přednost před znovu zasílanými bloky.
- Jedna mřížka vykreslovacích bloků 8 × 8, i pro nesouměrné starší výseky. Biomy, voda, vegetace a orientační body vycházejí z dodaných dlaždic a metadat. Serverové značky odchodu a návratu jsou viditelné jako brány. Budovy/osady, cesty a předměty používají stejný aktuální paket jako 2D, včetně serverem dostavěných budov. Mimo oblast, pro kterou server poslal osadu, se žádné budovy ani předměty neodhadují.
- Neznámý okraj zůstane zakrytý mlhou. Když potvrzené souřadnice přijdou před příslušným terénem, zobrazí se **Načítám místní terén…** v téže 3D scéně. Až paket dorazí, vykreslení se obnoví bez znovupřipojení. Server nadále rozhoduje o kolizích, růstu, obsazenosti, viditelnosti hráčů, Gemmě 4 a planetárních hranicích.
- V jedné chvíli nejvýš 32 bufferů terénu, nejvýš dva uploady nových bloků na snímek, jedna textura atlasu 256 × 128 RGBA (128 KiB), jeden dynamický buffer pro postavy (24/48 + vyprávěcí symbol starostky). Stěny chybějících bloků se obnoví jen při změně skutečných dlaždic či sousedství. Změna názvu samotná neposílá novou geometrii do GPU. Vykreslují se pouze blízké bloky, které mohou být v záběru. Po ustálení obrazu se další snímky nekreslí. Při ztrátě WebGL, ručním vypnutí nebo odchodu se prostředky uvolní; při obnově relace se místní terén znovu převezme ze serveru.
- Stávající plochá mapa včetně rozměrů planety 480 km zůstává beze změny. Tato změna nezapíná prototyp kulové topologie ani negeneruje celý svět.

## Ověření a návrat

V čistém izolovaném stacku se seedem fixture a PostgreSQL 17 (viz e2e/seed_browser_world.py) spusť:

```sh
npm --prefix client test
npm --prefix client run build
XLOP_E2E_URL=http://127.0.0.1:4173 python -m unittest discover -s e2e -p 'test_open_world_3d.py' -v
```

Stávající workflow testuje i Nginx/Uvicorn přes reálný WebSocket, sdílený pohyb a chování při výpadku WebGL, plynulou chůzi, úkoly, obnovu session, uložené stavby a inventář, a konfiguraci přechodu na Gemmu 4 bez změny Bridge. V testu 3D je Bridge simulovaný; novou inferenci Gemmy 4 na HP neměříme. Fyzický Samsung A23 a slabší integrovaná GPU zůstávají k praktickému ověření. Na Samsungu zkus znovu severní a západní průchod, návrat, chůzi s rozhlížením dvěma prsty a přepnutí z nabídky Více.

Rollback klienta: vrať předchozí obraz služby web (6d7b775 jako základ této větve), obnov stránku a ověř /health. Nevracej databázi, API ani AI Bridge; tato změna nic z toho nemění. Nepoužívej docker compose down -v. Bez schválení se nenasazuje.

## Screenshoty a benchmark

[Les na mobilu](open-world-3d/mobile-forest.png) · [Sever na PC](open-world-3d/desktop-north.png) · [Hory na PC](open-world-3d/desktop-mountains.png) · [Budova osady](open-world-3d/desktop-settlement.png) · [Surové měření](open-world-3d/benchmark.json). Velikost okna v mobilní verzi odpovídá emulovanému dotyku v Chromium; nejde o měření na Samsungu.

Měření opakuje stejných 24 potvrzených kroků ve vesnici s referenčním klientem 6d7b775 i s novým klientem (oba proti stejnému místnímu API). Třetí vzorek opakuje 24 kroků na severu v již streamovaném terénu. Použit Chromium headless, softwarový WebGL SwiftShader a sdílený Xeon Platinum 8573C. CDP měří hlavní vlákno karty, ne celkovou práci GPU ani RAM zařízení. P95 aktivních intervalů ignoruje mezery nad 140 ms, které mohou být pauzou nebo dlouhým snímkem; surové výsledky uvádějí také p95 všech intervalů a maximum. Zkouška nezaručuje stabilní FPS a neměří baterii.

Opakování: s oběma buildy povolenými ve stejném lokálním stacku nastav XLOP_BENCH_BASE_URL na referenční loopback klient a spusť python client/tests/open_world_benchmark.py. Volitelný XLOP_BENCH_API_PID sbírá CPU a RSS z místního procesu API.

| Scéna / sestavení | Medián / p95 všech intervalů | Průměr dávek na snímek | JS heap |
|---|---:|---:|---:|
| Mobil Nízká, vesnice, původní | 33,3 / 35,3 ms | 2,0 | 6,09 MiB |
| Mobil Nízká, vesnice, nové | 33,3 / 35,4 ms | 8,63 | 7,55 MiB |
| Mobil Nízká, sever, nové | 33,3 / 35,3 ms | 6,0 | 6,75 MiB |
| PC Normální, vesnice, původní | 16,7 / 26,8 ms | 2,0 | 6,46 MiB |
| PC Normální, vesnice, nové | 16,7 / 17,9 ms | 8,24 | 7,33 MiB |
| PC Normální, sever, nové | 18,65 / 37,9 ms | 6,0 | 6,73 MiB |

Každý vzorek měl přesně 24 pohybových paketů; po zahřátí nedošlo na této krátké trase k nahrávání statických bloků. Cache terénních bufferů v měřených nových záběrech měla 134–165 KiB (bez textury, framebufferu a režie ovladače). Služba API spotřebovala 0,07–0,09 CPU-sekund a měla 50,8–51,5 MiB RSS, bez tvrzení o změně serverového výkonu. Dávkování po blocích přidává lokální kreslicí volání a v PC vesnici i čas hlavního vlákna (0,38 → 0,74 s v tomto vzorku). Nelze z toho dovodit nárůst rychlosti; úprava dovoluje nezávislé uvolnění oblastí místo geometrie celého Echo.
