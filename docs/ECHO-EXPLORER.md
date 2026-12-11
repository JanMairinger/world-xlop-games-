# Průzkumník Echa (Issue #42, návrh k vyzkoušení)

V Gemma Village otevři **Úkoly · první výprava** (v celé obrazovce **Více → Úkoly**). U cedule přečti vzkaz, podle směru a souřadnic najdi stopu na východním břehu rybníka, pak ji zapiš zpět u cedule. Označený cíl v 2D má zlatý obrys. Ve 3D zůstává stejná trasa, směrová nápověda, tlačítko a klávesa E. Panel je volitelný a neblokuje pohyb; k úkolu se lze vrátit. Každý průzkumník má vlastní stopu i odznak. Nic se nebere ze společného inventáře.

- **Bez registrace**: stávající hostovský vstup, jen přezdívka; dočasný postup jde obnovit v téže hostovské relaci, dokud běží tentýž server a relace je v omezené cache. Odchod s ukončením relace, restart nebo vytlačení z cache může dočasný postup ztratit. Nepropojuje se s účtem.
- **S profilem**: jedna malá řádka na dvojici svět/profil. Přechody ověřuje server podle své vlastní pozice hráče, vlastníka WebSocketu a předchozí fáze. Znovu odeslané dokončení jen vrátí již uložený odznak. Není zapotřebí žádný nový přístup k datům hráče.
- Bez nové animace, herní smyčky nebo volání AI. V 2D jeden přepínaný obrys. Oddělená aditivní tabulka `xlop_explorer`; starší server ji při návratu ignoruje. Neměň mapu, stávající data světa ani účty.
- Jde o první autorský návrh výpravy, nikoli nově schválenou historii světa. Další brána/úkoly a ekonomika nejsou součástí tohoto PR.

## Testy a měření

Samostatný krok GitHub Actions spouští izolovaný PostgreSQL, herní API a web; nespouští Ollamu, AI Bridge ani jiného hráče, kterého by výprava potřebovala. Test používá dotykové 2D na šířce 320 px a desktop 3D se softwarovým WebGL. Kontroluje skrytí/návrat k výpravě, obnovu hosta, starý klient, dvě oddělená dokončení s profilem, odmítnutí nepřípustné a vzdálené akce, restart a idempotenci. Výsledek poskytne čas od načtení po první vzkaz a po odznak pro automatizovanou trasu. Artefakt `gemma-village-acceptance` obsahuje snímky, velikost DB i cílové tabulky před/po a jednorázový odečet CPU/RAM kontejnerů. Nejde o uživatelský playtest, fyzický telefon ani výkon HP.
