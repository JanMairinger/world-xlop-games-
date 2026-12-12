# XLOP Combat Engine · náhled na hradě

Vstup je za stávající odemčenou runovou branou. Deset hradních strážců má stejné stabilní identifikátory jako předchozí nepřátelé. Jednou získaná relikvie ani dříve poražení strážci se nemažou.

| Zbraň | Akce | Druhé tlačítko / F |
| --- | --- | --- |
| Královský meč | Animovaný sek na nejbližšího dosažitelného strážce | Krátký kryt jednoho úderu |
| Samopal | Podržením Akce nebo E automatická herní střelba v omezeném tempu | Přebít z rezervy |
| Photon X | Světelný projektil letí po trase potvrzené serverem | Nepoužívá munici |

V režimu hry jsou zbraně vedle ukazatele postupu; na PC jde přepínat také **1/2/3**. U střel směr určuje nejbližší hlavní směr, kterým ve 3D míří kamera; ve 2D směr posledního kroku. Zvuk lze ztlumit tlačítkem ♫. Přepnutím zbraně nelze přeskočit prodlevu výstřelu, zásobník se nepřepnutím nedoplňuje.

Strážci hlídkují v přidělených částech hradu, pronásledují hráče, dávají viditelně najevo chystaný sek, někdy kryjí a krátce viditelně reagují na zásah. Boj je pouze proti soukromým herním protivníkům; nejde o PvP. Gemma zůstává u příběhu a nápovědy, boj nemá žádné inference.

## Izolovaný test a návrat

Pouze ve vlastní testovací Compose instanci s odděleným svazkem zapni `WORLD_DREAM_COMBAT=1` a `WORLD_COMBAT_ENGINE=1`. Nový server nabídne nový protokol jen tehdy, když klient tuto možnost přijme. Bez druhého přepínače nebo u starého klienta zůstává původní režim. Vypnutí druhého přepínače vrací původní režim bez rollbacku databáze; nemění historii, profil, relikvii, mapu ani Gemmu. Zásobník, zvolená zbraň a zdraví patří do aktuálního průchodu, ne do uloženého příběhu.

`world.combat_engine` nezná Snění, PostgreSQL ani AI. Adaptér mu předá povolené dlaždice, stabilní kotvy, pásma stráže a bod odměny. Hradní integrace používá stejnou soukromou masku poražených jako #56. Lokální render má maximálně deset NPC a dva body dráhy najednou v existující dávce, stejný 256×256 atlas a ukončuje dočasný pohyb po animaci. Audio je syntetické, bez externích souborů.

## Rychlá kontrola výkonu a testů

V lokálním mikrobenchmarku osmi hradních průchodů (pět vzorků po 2 500 aktualizacích) trval tick + vytvoření dat pro klienta v mediánu 18,94 µs ve starém režimu a 20,59 µs v novém režimu. Čísla nezahrnují síť, databázi ani GPU; nejde o měření na HP nebo na telefonu.

Testy pokrývají samostatnou arénu mimo Snění, blokování stěnami, serverovou prodlevu, zásobník, reakci na zasažení, kryt, starý formát zpráv a původní uložený postup. GitHub CI přehrává obě verze hradního úkolu přes skutečný WebSocket a PostgreSQL; používá testovací simulátor Ollamy a mobilní emulaci.

## Opakovatelná tréninková aréna

Po vyzvednutí Věžní relikvie se **uvnitř hradu** v herním HUD a deníku ukáže tlačítko **Tréninková aréna**. Po potvrzení vznikne soukromá sada deseti strážců s plným zdravím a municí. K dispozici jsou všechny tři zbraně; žádná nová relikvie ani změna příběhu nevznikne.

- Trénink končí po 10/10, tlačítkem **Ukončit trénink**, odchodem zevnitř hradu, odpojením nebo restartem API. Po dobrovolném ukončení nebo návratu do hradu lze začít novou nulu; po vítězství slouží **Znovu bojovat**.
- Při porážce v tréninku se obnoví zdraví, munice a zbývající stráž, bez přemístění nebo ztráty již tréninkově poražených.
- Tréninkový stav existuje jen v herním spojení. Původní stav 10/10 a relikvie zůstávají v PostgreSQL a po opětovném připojení se normálně obnoví. Starší klient bez nového potvrzení schopností dostane původní stav bez ovladačů tréninku.
- Používají se existující přepínače `WORLD_DREAM_ENABLED`, `WORLD_DREAM_COMBAT` a `WORLD_COMBAT_ENGINE`. Není potřeba nová migrace ani změna dosavadního Compose překryvu. Na ověření používej syntetický svět v izolovaném projektu.
