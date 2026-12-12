# Navigace ve Snění (#52)

Na mobilu otoč displej na šířku, vstup do Snění a otevři **Mapa**. Vyber značku přímo na mapě nebo v seznamu. Barva a popis odlišují svědky, u kterých máš stopu, od dosud nenalezených. **Deník → Nejbližší svědek** vybere z těch, kteří chybějí; uvidíš i počet stop a aktuální úkol. U postavy se drž symbolu a jména, potom stiskni **Akce**.

Šipka v 2D směřuje podle světových stran, v 3D se otáčí podle kamery. Vzdálenost v metrech je vzdušnou čarou (4 dlaždice na metr), ne délkou trasy. Indikace **Po známé cestě** využívá známé průchozí dlaždice; **Přímý směr, ne cesta** označuje pouhou orientaci. Deník ani mapa neukazují řešení run. Po otevření brány zveřejní cíl finále. **Zpět do Gemma Village** navede k návratovému průchodu, který použiješ běžným tlačítkem Akce. Mapa neslouží jako teleport. Původní přehled světa zůstává dostupný přes **Atlas světa**.

## Implementace a omezení

- Mapa, deník i kompas používají registr veřejných navigačních cílů. Adaptér čte existující stav Snění a vlastní pokrok; jiné dobrodružství může dodávat své vlastní cíle. Výběr je v klientu, zachová se při změně 2D/3D a obnovení spojení, ne při odhlášení nebo změně dobrodružství.
- Mapa vykresluje pouze již přijaté dlaždice; zbytek je označen neznámým terénem. Lokální trasa se přepočte jen po změně cíle, pozice nebo terénu. Při rozhlížení se přepočte směr vůči kameře, nikoli trasa. V 3D je jméno poblíž svědka omezeno vzdáleností, výhledem a známým terénem.
- Nebyl přidán žádný požadavek na server ani inferenci, nový protokol, databázová migrace nebo změna uložených dat. Případný návrat stačí provést obnovou předchozího webového buildu. Do produkce se tímto PR nic nenasazuje.

## Testy

- `npm --prefix client test`; `npm --prefix client run build`.
- Prohlížečový test `e2e/test_adventure_navigation.py` spouští CI v izolovaném prostředí Dream Engine s PostgreSQL. Obsah generuje pevná testovací odpověď, nikoli živá Gemma. Scénář používá dotykové Chromium na šířku (844 × 390) a softwarový WebGL. Fyzický Samsung ani spotřeba baterie se tím neměří.

| Mapa | Deník | Směrovka ve 3D |
| --- | --- | --- |
| [Mapa a postavy](adventure-navigation/mobile-map.webp) | [Deník při 2/3 stop](adventure-navigation/mobile-journal.webp) | [Směr a vzdálenost](adventure-navigation/mobile-hud.webp) |

[Časování snímků z emulace](adventure-navigation/mobile-metrics.json) je krátký klidový vzorek se zobrazenou navigací, ne benchmark fyzického telefonu.

Mikrobenchmark v Node na vývojovém stroji: 2 500 tras napříč otevřenou oblastí 64 × 64 po zahřátí, p50 0,125 ms, p95 0,202 ms. Fronta a dvě pole používají nejvýše 20 KiB typovaných dat na takovou trasu (nepočítá runtime a DOM). Při otáčení šipky se toto hledání nespouští.
