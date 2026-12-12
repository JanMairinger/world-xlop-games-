# Dream Engine A2: modulární hrad ve 3D

V Snění uvidíš hrad už od návratového průchodu. Zvedá se nad cestou a neschovává se, než se načte nejbližší terén. Před bránou se dá rozhlédnout po věžích, po vyřešení run projít pod zvednutou mříží na dlážděné nádvoří a dovnitř hlavní síně. Cesty, stromy, skalní výchozy a mlha používají původní retro styl. Stávající ovládání, hledání svědků i návrat do vesnice zůstávají.

## Stavebnice, ne nová mapa

- Skladatel má moduly pro vysoké hradby s cimbuřím, nárožní i vstupní věže, bránu s mříží, nádvoří a keep s větší střechou a průchozí halou. Tři sady mění výšku, rytmus opevnění a zakončení věží: **citadel**, **spire**, **bastion**. Příslušná dlaždice vlastní svou geometrii; pod stříškami zůstává původní světlá výška a průchodnost. Věžní patra zatím nejsou přístupná.
- Server z původního seedu a zvolené sady odvodí skutečné převýšení v devíti stupních. Po schodech roste výška kamery, postav a předmětů; hra neposílá žádný nový příkaz pohybu. Výška mezi dvěma potvrzenými kardinálními kroky plynule přechází. Hráč si nemůže poslat libovolnou výšku nebo přeskočit mříž. Běžné Echo zůstává na původní rovině.
- Uložený legendární plán, raster, souřadnice, runy ani pokrok se nepřepisují. Stejná cesta vede ke všem dosavadním svědkům, bráně, závěru i návratovému průchodu. Nový profil výšek je navázán na původní mapu a každý sousední tah má rozdíl nejvýš jeden krok. Mění se vzhled a výška terénu, ne průchodnost nebo podlahová dispozice stávající výpravy.
- Možnost pro **nový** návrh: v oddělené laboratoři lze přidat `--castle` k `tools/dream_smoke.py`. Gemma může vybrat jednu ze tří schválených sad podle významu místa a legendy. Nenavrhuje výšková čísla, kód ani souřadnice. Uložený A1 svět bez samostatného výběru dostane sadu odvozenou od svého původního biomu. Kvůli nové architektuře se na stávajícím světě model nespouští. Rozšířený formát je otestován se simulovanou odpovědí; nový výstup ze skutečné Gemmy 4 se při tomto úkolu neověřoval.

## Druhá výtvarná úprava

- **Brána:** stupňované kamenné ostění, patky pilířů a zavěšený prapor. Mříž stále zvedá původní hádanka a po otevření zůstávají všechny vnitřní detaily nad průchodem.
- **Opevnění:** pravidelné kamenné pilastry člení dlouhé stěny, římsy a prapory zvýrazňují vstup a nárožní věže. Měsíc a věž tvoří znak hradu.
- **Nádvoří a síň:** odlišné obruby dláždění, znak uprostřed nádvoří, prapory na čele síně a výzdoba zadní stěny za závěrem příběhu; viditelný dřevěný strop s příčnými trámy. Jde o výtvarné moduly stávajícího půdorysu, ne o novou mapu nebo další patro.

Vše vzniká ve stejných 3D blocích jako původní hrad a znak využívá poslední volné políčko původního atlasu. Přibyly vrcholy geometrie, ne nové textury, samostatná kreslicí volání, požadavky na síť, AI nebo změny uloženého světa. Vzdálená zjednodušená silueta se nemění.

## Snímky ze hry

[Výhled na PC](dream-castle-3d/desktop-panorama.webp) · [Přístup v emulovaném mobilním režimu](dream-castle-3d/mobile-approach.webp). Pořízeno přímo ve hře, se syntetickou výpravou.

Přímé porovnání brány ve stejném záběru: [před úpravou](dream-castle-3d/mobile-gate-before.webp) · [detailnější ostění, prapory a členění zdiva](dream-castle-3d/mobile-gate-details.webp). Oba snímky v dotykové emulaci 844 × 390.

## Nároky

Terénní výšky se přidávají jen ke známým blokům uvnitř Snění. Lokální okno je tam nejvýše 3 × 3 bloků 8 × 8, i napříč původním rozdělením regionů; nikde jinde se stream nezměnil. Renderer má stále strop 32 detailních GPU bloků, nejvýš dva uploady za snímek, jediný pixelový atlas a žádné nové závislosti. Samostatná hrubá silueta vzdálených částí je jeden buffer a nejvýš jedno kreslení na snímek, nevystupuje v kolizi a nedodává hře žádné nové dlaždice. Režimy grafiky zůstaly **Nízká** max. 640 × 360 / 30 FPS a **Normální** max. 960 × 540 / 60 FPS.

## Ověření a návrat

Jednotkové testy jsou v `client/tests/` a `backend/tests/`. Hra se ověřuje v odděleném PostgreSQL a Chromium s původní syntetickou výpravou: emulovaný dotyk, výhled na hrad od portálu, chůze do kopce, rozhlížení bez pohybových paketů, blokovaná brána, správné runy, nádvoří a síň, dokončení ve 3D i 2D a restart s nenarušenou identitou a postupem. CI ukládá snímky v artefaktu `dream-engine-evidence`. Běh ve SwiftShaderu simuluje zařízení; neudává FPS fyzického Samsungu.

V jednom měřeném desktopovém pohledu od vstupu (Chromium SwiftShader) měl obraz 7 kreslicích volání a 6 detailních bloků s celkem asi 127 KiB samostatných mesh bufferů, mimo texturu, vzdálenou siluetu a renderovací plochy. Nejde o zátěžové maximum ani měření fyzického zařízení.

Měřený pohled na bránu před a po druhé úpravě: 11 kreslicích volání a 12 bloků v obou případech. Samostatné GPU mesh buffery 295 920 → 334 944 bajtů (nárůst 38,1 KiB) při stejném režimu, poloze vůči bráně a úhlu kamery. Jde o jeden snímek ve SwiftShaderu, ne o FPS nebo spotřebu na fyzickém telefonu.

Není potřeba databázová migrace. Případný návrat po budoucím schváleném nasazení vrátí pouze předchozí obraz API a webu; DB, Bridge ani uložený postup se nevracejí. Starý klient může dál používat stejnou mapu a průchody bez zobrazení nové výšky.
