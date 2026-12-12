# Castle Builder – Royal Edition

Navazuje na [modulární hrad](DREAM-CASTLE-3D.md). Tvar a barevnost vycházejí ze schválené předlohy: světlý kámen, modré střechy a zlato v teplém večerním světle. Nejde o vložený obrázek hradu. Materiály, obloha i každý díl jsou namalované nebo složené v herním rendereru.

## Hratelná verze

- Kulaté věže se skutečnými polygonálními plášti a špičatými střechami, vysoký střed paláce, nižší křídla, kamenné římsy, opěrné pilíře a cimbuří. Gotická okna, modrozlaté prapory, vlastní erb a pochodně jsou opakovaně použitelné moduly.
- Lomený oblouk tvoří skutečný otvor nad původní průchozí dlaždicí. Zavřenou bránu stále hlídá server; po správných runách se stejná mříž zvedne. Za bránou se dá pokračovat přes nádvoří k závěru a vyjít původním průchodem. Horní patra a střecha nejsou nové hratelné prostory.
- Tři terasy na skalním výběžku. Dlážděná trasa má 35 existujících dlaždic, od průchodu spolehlivě stoupá k bráně a vyhne se všem čtyřem variantám jižního místa. Původní chodníky, blokované dlaždice a polohy postav zůstaly tak, jak byly.
- Vzdálené hory a oblaka tvoří úsporná panoramatická textura. Stín a barva kamene jsou předpočítané na plochách; mlha, světlo a pochodně nepoužívají částice, dynamické stíny ani další požadavky na server.
- Tři dosavadní sady `citadel`, `spire`, `bastion` skládají stejné stavební prvky s různými proporcemi. Gemma může použít existující výběr sady pro nový návrh; zatím nemůže volně rozmísťovat jednotlivé díly. Stávající uložený návrh se znovu negeneruje.

## Nároky a kompatibilita

Detailní věže mají 12 stran, vzdálené 8. Silueta má jeden neměnný GPU buffer pro oblast. Detail zůstává u nejbližších známých bloků, nejvýš 32 bufferů a dva nové uploady za snímek. Nová obloha znamená jedno kreslení navíc pouze uvnitř Snění. Barvy včetně oblohy jsou v jednom pixelovém atlasu 256 × 256 (RGBA 256 KiB), bez externích modelů a závislostí. Výšky se počítají jednou deterministicky v dosavadní mřížce 64 × 64; každá průchozí hrana má stále rozdíl nejvýš jednoho výškového stupně.

Žádné změny databáze, souřadnic, párování, příběhu, run, postupů hráčů ani protokolu. V obyčejném světě mimo Snění se Royal výšky ani obloha nepoužijí. Návrat po případném budoucím schváleném nasazení vrátí obrazy předchozího API a webu bez obnovy databáze. Tento návrh nic nenasazuje.

## Ověření

- `npm --prefix client test`; `npm --prefix client run build`.
- Izolovaný PostgreSQL 17: backend 237 prošlo, 1 nepovinný test vynechán. Kontrola neměnného rastru, čtyř podob jižního místa, průchodnosti, stoupání a výškových rozdílů na hranách.
- Scénář v Chromium (SwiftShader, izolovaný PostgreSQL, syntetický návrh): desktopový průchod s oběma profily, brána, návrat, restart a nezávislé uložení; mobil 844 × 390, joystick, rozhlížení a cesta po skutečných dlaždicích v 3D. Nejde o benchmark FPS na fyzickém Samsungu.

## Snímky ke schválení

Toto jsou snímky z hratelného lokálního buildu, nikoli referenční obrázek.

| Vyhlídka z terasy | Gotická brána zblízka |
| --- | --- |
| [PC](dream-castle-royal/desktop-terrace.webp) | [PC](dream-castle-royal/desktop-gate.webp) |
| [Mobil na šířku, emulace](dream-castle-royal/mobile-terrace.webp) | [Mobil na šířku, emulace](dream-castle-royal/mobile-gate.webp) |
