# Plynulejší chůze v 2D a 3D · #40

Chůze na klávesnici, směrovém tlačítku i virtuálním joysticku má jednu
společnou nejkratší prodlevu 250 ms (4 dlaždice/s, na měřítku Echo 1 m/s).
Při pomalejším spojení se čeká na skutečnou odpověď: v letu je nejvýš jeden
krok a protokol, rychlostní limit serveru i řešení kolizí se nemění.
Zdroj ovládání ani změna směru nemohou prodlevu obejít v běžném klientu.
Nejde o nový serverový limit pro staré klienty či boty.

Krok viditelně začne až po potvrzené změně vlastní pozice, nikoli po odpovědi
o pohybu někoho jiného. Jednotlivé potvrzené sousední kroky se obvykle
vykreslují 235 ms. Při blízkém pomalejším sledu snímků se interpolace podle
rozestupu *potvrzení* prodlouží, nejvýš na 315 ms. Přerušená změnou směru
se dokončí na předchozí ose, takže zkratka neprořízne roh. Nesousední skok
bránou se zobrazí přímo na cíli. Pohled v 3D a pohyb ostatních postav
(včetně Gemmy) si nechávají původní pravidla. Po uvolnění se další krok
neodešle, ale jeden již odeslaný krok se může ještě potvrdit. Při ztrátě
potvrzení po 2,2 s se klient znovu připojí bez automatické chůze nebo
opakování nejistého kroku. Rychlé opakované poklepání uvnitř jednoho
intervalu klient nepřevádí do fronty.

Změna je pouze v klientu, bez nové závislosti, databázového zásahu a
změny geometrie. Návrat znamená vystavit předchozí sestavení klientu,
bez migrace nebo změny účtů či světa. Před nasazením je vhodné krátké
ověření na skutečném Samsungu.

## Ověření

`npm test`: potvrzený krok, jiný hráč bez potvrzení, zachování prodlevy při
zamítnutí, teleport a zatáčka. `e2e/test_walk_confirmed.py`: skutečné API a
Chromium, 100/300 ms testovací prodleva ve zpracování potvrzení, změna
směru, ztráta viditelnosti, 3D joystick i pohled druhým prstem současně.
Dále stávající testy bran, WebGL, účtů, mapy a restartu. Bez odesílání
herních paketů při samotném rozhlížení (stávající regresní test).

Benchmark `client/tests/walk_benchmark.py` běží jen na loopbacku: napřed
použij klient na `255fa1d`, pak stejné Uvicorn/Nginx/PostgreSQL 17 API s
kandidátem. Na každé větvi šest krátkých úseků, 36 potvrzených kroků v 2D
a dalších 36 v 3D. Měří rozestup potvrzení, skutečný posun kamery při
vzorkování prohlížečem, práci hlavního vlákna, paměť JS a API CPU/RSS.
Chromium se zmenšeným dotykovým viewportem a SwiftShaderem není měření
rychlosti nebo baterie fyzického telefonu.

## Naměřený vzorek

Chromium headless + SwiftShader, lokální testovací Xeon Platinum 8573C,
stejné 36krokové trasy. FPS neodvozujeme z callbacků: „snímky s pohybem“
srovnávají skutečnou změnu polohy kamery při stejném vzorkování v době
mezi potvrzeními (Low stále kreslí max. 30 fps). Perf/heap jsou krátké
vzorky ze sdíleného stroje, ne důkaz zrychlení nebo stejné spotřeby. Všechny pokusy dostaly potvrzení, bez
přidaných pohybových paketů.

| Metoda | 2D před → po | 3D dotyk Low před → po |
| --- | ---: | ---: |
| Medián rozestupu potvrzených kroků | 179,6 → 251,4 ms | 179,6 → 251,1 ms |
| p95 rozestupu potvrzených kroků | 194,0 → 283,4 ms | 201,4 → 315,4 ms |
| Podíl vzorkovaných snímků s posunem kamery | 56,7 → 89,1 % | 37,3 → 49,7 % |
| p95 rozestupu vzorků prohlížeče | 16,7 → 16,8 ms | 16,7 → 16,8 ms |
| Hlavní vlákno prohlížeče (TaskDuration) | 13,99 → 16,60 % | 6,53 → 9,33 % |
| JS heap na konci | 6,31 → 6,27 MiB | 7,45 → 6,27 MiB |
| CPU API za trasu / RSS API na konci | 0,10 → 0,13 s / 50,8 MiB v obou | 0,10 → 0,13 s / 51,3 MiB v obou |

[Úplný výstup](walk-benchmark.json).
