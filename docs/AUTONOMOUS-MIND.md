# Autonomous Mind Engine A · simulované potřeby

První fáze [Issue #35](https://github.com/JanMairinger/world-xlop-games-/issues/35) rozšiřuje stávající autonomní život. Jde o herní simulaci motivací, nikoli o vědomí, emoce či stav skutečné bytosti.

## Pět stupnic, žádné povinné úkoly

| Potřeba | Co ji mění |
| --- | --- |
| Zvědavost (výchozí 50) | Pomalu roste v aktivním čase a klesá po skutečné návštěvě. Už známé místo má menší účinek; pamatuje se až 32 posledních různých míst. |
| Kreativita (35) | Pomalu roste, klesá až po skutečném zápisu platné legendy nebo vzniku stavby, ne za samotný návrh ani neúspěch. |
| Společenský kontakt (25) | Roste pomalu. Klesá po dokončeném rozhovoru, který zahájil hráč se souhlasem; nemá samostatnou veřejnou akci a nikdy nikoho neoslovuje. |
| Potřeba bezpečí (20) | Po opakovaně zablokované skutečné cestě stoupne. V klidu postupně klesá. Simulace nevymýšlí nové hrozby. |
| Únava (10) | Roste po provedených krocích nebo dokončené tvůrčí činnosti. Klesá jen během skutečně uběhlé aktivní části zvoleného odpočinku. |

Most obdrží kompaktní pětici a poslední ověřený druh činnosti, nikoli text soukromých rozhovorů, nová osobní data nebo zdůvodnění volby. Nabídka zahrnuje **odpočinek i nečinnost**, bez ohledu na hodnoty škál. Server nehledá nejvyšší číslo a nevybere podle něj cíl. Umožňuje pouze kroky ze stávajícího plánovače a prohlášené možnosti. Legendou se zabývá, když ji model zvolí na navštíveném místě v rámci dosavadní kvóty. Stavby nadále vyžadují zvláštní dosavadní opt-in a platný pozemek. Model nemůže měnit skóre, vymýšlet pozice ani přepisovat rozměry Echo. Nedosažitelná volba se odmítne. Po dokončení trasy může postava zvolit, co dál, bez automatického zápisu odpočinku či vynucení legendy.

## Uložení, čas a soukromí

V PostgreSQL je jedna verze stavu na existující dvojici UUID světa a společníka. Skóre jsou celá čísla v interních dílcích a v UI se zobrazují 0–100. Ukládají se u dosavadních změn herního stavu, nikoli každý snímek nebo každou sekundu. Připravované a opakované pokusy se nepočítají jako úspěchy. Změny za přijatou legendu, stavbu a soukromou odpověď se zapíší ve stejné transakci jako příslušný herní výsledek; kredity se deduplikují pod zámkem řádky v omezeném okně posledních 32 identifikátorů. Historický opakovaný přenos ze starého kola je už odmítnut stávající epochou/platností požadavku.

Čas se počítá pouze za připojené a povolené autonomní běhy z monotónních hodin. Nejvýš 60 sekund se doúčtuje na jeden skutečný bod uložení; po výpadku se zmeškaný čas ani akce nedohánějí. Při cíleném vypnutí autonomie se uloží poslední aktivní úsek a další postup zamrzne. Náhlé odpojení může ztratit krátký dosud neuložený úsek. Odpočinek má strop 45 sekund uznatelného aktivního času, i při chybě nástěnných hodin. Existující odstup kroků 5,1 s a čtyři autonomní inference za 60 s na svět zůstávají. Další model se nevolá kvůli měřičům, krokům, odpočinku ani růstu skóre. Přímý dotaz hráče má jako dosud přednost.

**Moje AI → Simulované potřeby** používá stejnou vlastnickou autorizaci jako profil a existující občasné načítání pouze při otevřeném profilu. Ukazuje hodnoty, čas uloženého vzorku, zvolený cíl a případný nejdřívější čas další volby. Neslibuje živý průběh mezi body uložení. Nepřipojený či nepodporovaný most a pauza jsou výslovně označeny. [Mobil](autonomous-mind/mind-mobile.png) · [desktop](autonomous-mind/mind-desktop.png) (Chromium).

## Izolované zapnutí, kompatibilita a návrat

Funkce se ve výchozím stavu **nezapíná**. Pro test použij samostatný svět s prázdnou databází/testovacími daty, nastav WORLD_MIND_ENABLED=1, používej aktuální Bridge a povol autonomii pouze u vytvořeného testovacího společníka. Bridge inzeruje doplňkovou schopnost xlop.mind.v1. Bez ní server stále mluví původním v3 a používá stávající autonomii, aniž hromadí potřeby. Rozhovor a lore rámce nepřenášejí nové skóre. Tato větev navazuje na #31, takže zachovává omezenou opravu zacykleného dialogu; ta se neuplatňuje na rozhodování o cílech. Ollama a /v1/chat/completions používají stejnou validaci voleb. Kompatibilita llama.cpp byla testována simulovaným poskytovatelem, ne skutečnou inferencí.

Použití testovacího Compose a opakování přesného testu je ve workflow: samostatný projekt a port 4185, bez produkčních svazků. Před nasazením zálohuj databázi, ověř obnovu a připrav předchozí obraz aplikace i mostu. Nastavení WORLD_MIND_ENABLED=0 po restartu vrátí původní chování, ale uložené potřeby nesmaže. Pokud je nutný binární návrat, prostě spusť předchozí verzi na téže databázi. Nepouštěj žádný příkaz na odstranění původních řádek, svazků nebo párování. B není aktivní; žádné nové dlouhodobé úkoly, expanze mapy, ekonomika ani požadavky na přítomnost lidí.

## Testy a výkon

- Testy pokrývají čas, saturaci, ukončený vs. opakovaný výsledek, výpadek hodin, souběžnou deduplikaci PostgreSQL a zavádění/vypnutí vedle původních účtů. Izolovaný WebSocket a Chromium ověřují stávající v3 variantu, zastavení, restart, ochranu soukromého profilu, odpočinek a konsenzuální rozhovor.
- e2e/mind_live.py je samostatná zkouška bez jediného herního WebSocket klienta. Na izolované databázi se připraví kontrastní výchozí hodnoty, pak skutečná CPU Gemma 3 1B zvolí z legitimní nabídky. Test odpověď nevynucuje; zvolený děj se ověří v kronice. Seed je jen v reprodukčním testu, ne v aplikaci. Výsledek modelu není zárukou budoucí volby.
- [Naměřený benchmark](autonomous-mind/benchmark.json): stejný serverový program s funkcí vypnutou a zapnutou, dvě nové PostgreSQL databáze, stejných 8 skutečných kroků na Severní pěšinu a jedna obsloužená volba (simulovaná odpověď kvůli identické trase). Rozestup kroků se vzorkoval každých 100 ms: p50/p95 5,129/5,149 s vs 5,131/5,143 s; CPU API 0,15 s v obou případech, špička RSS 84 712 → 86 020 KiB. Ke stejné trase při zapnuté funkci přibylo 11 změn jediné řádky potřeby; nárůst testovací databáze 48 → 120 KiB (alokace stránek, ne každá další trasa). Nejde o měření HP ani o test renderování. Reprodukční skript: e2e/mind_benchmark.py.

## Integrace s planetou Echo

Draft #36 zahrnuje aktuální main s hranicemi Echo, Atlasem, neaktivním prototypem švů, svislým pohledem v 3D a potvrzením průchodu branou. CI ponechává samostatný test zotavení dialogu a samostatný svět pro ověření soukromí potřeb. Integrační migrace navíc zapíná potřeby až na ověřené obnovené kopii syntetického světa: používá původní párovací token, ověřuje stav po restartu a přitom kontroluje nezměněný otisk původních historických záznamů. V produkci zůstává nastavení beze změny.
