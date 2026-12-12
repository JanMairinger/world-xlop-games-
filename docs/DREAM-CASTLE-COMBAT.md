# Hradní stráž a věžní poklad

Volitelná první verze souboje pro **izolovaný test**. Příběh Snění, svědci, nápověda Gemmy, původní runová brána a návrat do Gemma Village zůstávají. Starší klient ani server nepřidají neznámou bojovou akci.

## Jak hrát

1. Posbírej tři stopy a otevři runovou bránu jako dosud. Za ní začne souboj. V režimu 3D se objeví meč a ukazatele života a poražených.
2. Na mobilu stiskni **Akce / Útok**, na PC **E**. Úder zasáhne jen nejbližšího dosažitelného zombíka v přímé řadě, nejvýš dvě herní dlaždice daleko. Zeď úder zastaví. Každý zombík potřebuje dva zásahy; mezi údery je nejméně 0,32 s.
3. Čtyři protivníci hlídají první nádvoří, tři galerii a tři prostor u hlavní síně. Když se přiblížíš, zkusí tě pronásledovat v jejich části hradu. Útok zblízka mají s krátkou prodlevou, takže můžeš ustoupit. Po porážce se hráč vrátí za bránu s plným životem, dosažení se neodečítají.
4. Po **10/10** se v mapě označí poklad a zpřístupní truhla u paty severovýchodní věže (ne v novém horním patře). Přistup k ní a použij **Akci / E**. Věžní relikvie se přizná právě jednou a zůstane uložená. V téhle první verzi je potvrzením dokončení hradního úkolu, ne předmětem na prodej v běžném inventáři.

Boj je samostatný pro každého hráče. Ostatní uvidíš jako dosud, ale nesdílíte zombíky, zdraví ani truhlu. Zombíci jsou herní simulace s pevným limitem, ne Bridge nebo model. Gemma dál slouží příběhu a nápovědě.

## Zapnutí a návrat

Boj je **ve výchozím stavu vypnutý**. V oddělené lokální nebo testovací sestavě s hotovým Sněním nastav `WORLD_DREAM_COMBAT=1` a použij nové varianty obrazů webu/API. Zapnutí přidá tabulku `xlop_dream_combat` navázanou na stávající soukromý postup Sněním. Zapíše se jen maska konkrétních poražených a vyzvednutí relikvie. Existující účty, mapa, runy, databázové záznamy i postup příběhu se nepřepisují. Zdraví, rozestavení a časovače se po opuštění obnovují, uložení poražení nikoli.

Návrat stačí provést vypnutím přepínače nebo vrácením obrazů API a webu; tabulka může zůstat. Není potřeba obnova databáze nebo nový svět. V produkci se tímto PR nic nemění.

## Testy a výkon

- Simulované hodiny: původní rastr, deterministická desítka, dočasná nezranitelnost, cooldown, dosah, zásah, zdi, průchod od brány až k truhle a soukromé uložení.
- PostgreSQL 17: přechod ze stávajícího Snění, jedna odměna, přesná maska poražených, dva oddělené profily a zachovaný původní postup.
- Renderer používá stejný atlas. Nejvýše deset sprite nepřátel, pokladnice v jedné dávce, meč v obrazovkové vrstvě bez vlastního herního cyklu. Když nikdo nebojuje, serverová smyčka spí. Bez nových závislostí či modelových volání.
- `e2e/test_dream_combat.py`: izolované Chrome/SwiftShader s dotykem na šířku, skutečný WebSocket a PostgreSQL; vizuální výstupy ukládá job Dream Engine. Nejde o fyzický test konkrétního telefonu.

V izolovaném prohlížeči prošel plný mobilní průchod: 20 úspěšných útoků, 103 kroků v bojové části, všech 10 zombíků, samostatný postup druhého profilu a odměna po skutečném restartu API. Čas celého skriptovaného testu byl 121 sekund; není to odhad hráčského času. Na PostgreSQL 17 prošlo 243 backendových testů (1 nepovinný vynechán) a 27 klientských testů. Ověření nevycházelo z živých účtů ani nevyžadovalo model pro nepřátele.

[S mečem na nádvoří](dream-castle-combat/mobile-courtyard.webp) · [Otevřená pokladnice](dream-castle-combat/mobile-treasure.webp) · [Získaná věžní relikvie](dream-castle-combat/mobile-reward.webp). Snímky z emulace 844 × 390.
