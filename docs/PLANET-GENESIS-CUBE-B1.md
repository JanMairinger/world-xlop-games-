# Echo B1 · vnitřní prototyp kulové topologie

Tato větev navazuje na [fázi A](PLANET-GENESIS-0.9.0.md) a Issue #32. Jde o spuštěný **prototyp souřadnic**, ne o zpřístupnění celé mapy. Běžící hra tyto souřadnice dosud nepoužívá. Není zapnuto generování nové plochy, veřejné API se nemění, databáze se nemigruje. Zachovávají se stávající hráči, spawn, Gemma, paměť, brány, stavby a všechny staré identifikátory.

## Síť a přechody

Povrch má šest stěn krychle promítnutých na kouli. Každá buňka má jedinou adresu **cube-v1 / stěna / u / v** a patří právě jedné stěně. Pohyb je po celé délce celočíselný a používá právě jeden směr osy. Tabulka 24 směrovaných švů se odvodí z pevných orientací. Přechod vybere protilehlou hranu, přenese její index (u některých švů obráceně) a aktualizuje orientaci postavy. Pohyb vzad přes tentýž šev vrátí původní buňku. Diagonální průchod přes roh neexistuje. Projekce je oddělená a nepoužívá se při ověřování kroků.

    síť krychle (schematicky)
          +Z (severní pól)
           |
    +X → +Y → −X → −Y → zpět +X   (rovníkový prstenec)
           |
          −Z (jižní pól)

Póly jsou ve středech stěn +Z/−Z, ne v koncových řádcích atlasu. Na švech mohou dvě stěny sdílet stejný geometrický vrchol, nikoli stejnou adresu buňky. Jedna stěna má přesně 480 000 intervalů na ose; čtyři stěny mají po rovníku 1 920 000 intervalů. Na hranicích těchto rovníkových buněk je krok přesně 25 cm po kružnici. Test trasy středů buněk ověřuje uzavření prstence, nikoli přesnou vzdálenost herního pohybu mimo rovníkovou linii.

Na malé kouli o šířce 8 buněk jsme projeli 32 unikátních adres a vrátili se na stejnou buňku se stejnou orientací. Celý malý povrch je souvislý, každá geometrická hrana patří dvěma buňkám a Eulerova charakteristika je 2, nikoli 0 jako u toru. Testy ověřují všechny švy, přetočení indexu, severní/jižní póly, rohy a společné vrcholy na několika velikostech.

## Staré souřadnice nemigrují naslepo

Celý omezený výřez z fáze A je rezervován na +X kolem středu a daleko od švů. Převod je u = C + X, v = C − 1 − Y, kde C = 240 000. Původní X tedy roste na východ, původní Y dolů (jižně). Převod je vratný a je zarovnaný na hranice 32×32. Každá taková adresa se **před jakýmkoli výpočtem nového ID** pošle zpět stávající autoritě s původním (X, Y). Tento adaptér nikdy nepřevádí jména ani nepřepisuje regionové ID původního světa. Původní brány zůstávají výjimkami v grafu; nejsou fyzickým měřením vzdálenosti.

Pro novou adresu mimo rezervaci prototyp spočítá jeden ukotvený region 32×32, chunk 8×8 a deterministické ID/seed podle UUID světa, verze a kanonické adresy. Rozhodnutí je bez stavové cache a bez IO; nic se zatím nevyrábí ani neukládá. Neplatné, nekánonické (např. s nulou navíc) nebo obrovské souřadnice se odmítnou před jakoukoli produkcí dat. Nevzniká žádné nové oprávnění pro model ani administrativní přenastavení rozměrů.

## 25 cm a hranice metriky

Základní kontrakt zůstává 480 km po rovníku a 25 cm na rovníkový interval. Šest stěn krát 480 000² znamená 1 382 400 000 000 **logických adres**, ne fyzických čtverců o stejné ploše. Na mříži nelze zároveň dodržet přesně stejnou délku každé hrany a stejné čtverce na skutečné kouli. Projekce ekviangulární krychle zachovává rovník, ale ne plošnou rovnoměrnost: vzorek 49 buněk na stěně naměřil délky hran 17,68 až 25,00 cm a plochu 0,04419 až 0,06250 m². Jsou to body vzorku, ne změřené globální minimum/maximum. Součet ploch malé zkušební sítě se číselně rovná ploše celé koule.

Pro další krok doporučuji zachovat **jednotnou herní rychlost** v logických krocích, fyzickou metrickou vzdálenost počítat odděleně podle skutečné projekce a tento rozdíl přiznat. Pokud má 25 cm znamenat skutečně změřenou délku pohybu po každé hraně, místo rozšíření pravidel beze změny hry je nutné zvolit fyzikální pohyb mimo mřížku nebo jiné členění. Nenastavovat to tiše. Další vrstva po revizi: držená hranice mapy, lenivá tvorba terénu po chuncích, spojité cesty přes švy, synchronizace 2D/3D, oddělená migrace a návrat. Tento prototyp na to nedává provozní souhlas.

## Reprodukce a výkon

    PYTHONPATH=backend python -m pytest -q backend/tests/test_planet_topology.py
    python tools/demo_echo_globe.py --mini 8 --steps 100000

[Naměřený protokol](planet-genesis/cube-proof.json): 23 testů topologie; samostatný offline průchod 100 tisíc kroků na běžném CPU, přibližně 1,27 µs na krok. Python tracemalloc sledoval nanejvýš 408 B nových živých alokací během samotného kroku/běhu prototypu; **nejde o RSS interpretu nebo hry**. Nula vygenerovaných dlaždic a nulové zápisy na disk z algoritmu. Nejde o měření HP, sítě ani vykreslování. Launcher úmyslně nedovolí projet plný rovník v ověřovacím režimu malé koule.
