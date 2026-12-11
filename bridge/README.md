# Moje AI: místní most pro XLOP WORLD 0.3.1

Most běží **u modelu**, nezávisle na herním serveru. Připojuje se ven ke zvolenému světu a posílá pouze omezené herní návrhy na vyžádání světa. Herní server nikdy nedostane adresu modelu, jeho klíč ani přístup k zařízení. Pro lokální zkoušku použij oddělený testovací svět, nikoli produkci.

## Linux

Z kořene repozitáře, s Pythonem 3.11 nebo novějším:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r bridge/requirements.txt
```

Spusť Ollamu podle vlastního prostředí a zvol model, který už na zařízení máš. Ve světě otevři **Profil → Moje AI**, vytvoř společníka, zapni sdílení omezeného herního kontextu, odpozastav jej a vygeneruj jednorázový kód. Pak v terminálu:

```sh
python bridge/xlop_bridge.py pair http://127.0.0.1:4173
python bridge/xlop_bridge.py run --provider ollama --model TVUJ_LOKALNI_MODEL
```

Zadej kód na vyžádání, **ne jako argument** příkazu. Výchozí Ollama origin je `http://127.0.0.1:11434`. Pro místní llama.cpp se zapnutým OpenAI kompatibilním HTTP serverem:

```sh
python bridge/xlop_bridge.py run --provider llamacpp \
  --model-url http://127.0.0.1:8080 --model TVUJ_ALIAS_MODELU
```

Je-li nutný klíč modelu, zadej ho jen na svém zařízení do proměnné prostředí:

```bash
read -r -s -p 'Klíč místního modelu: ' XLOP_MODEL_TOKEN; printf '\n'
export XLOP_MODEL_TOKEN
python bridge/xlop_bridge.py run --provider ollama --model TVUJ_LOKALNI_MODEL
unset XLOP_MODEL_TOKEN
```

Most přijímá model pouze na **číselné loopback IP** (`127.0.0.1` nebo `[::1]`). Vzdálený svět musí používat HTTPS/WSS s důvěryhodným certifikátem. Čisté HTTP/WS dovolí jen na loopbacku, případně přes tvůj existující SSH tunel. Nový veřejný port ani příchozí spojení na zařízení nejsou potřeba. Pro druhý nezávislý svět můžeš použít například `--state ~/.config/xlop-world/druhy.json` **před** `pair` i `run`.

Jednorázový kód se po výměně neukládá. Přístup ke světu je v `~/.config/xlop-world/bridge.json` s oprávněním 0600; adresář má být 0700. Nesdílej jej a neukládej do Gitu. **Odpojit** v profilu zastaví aktivní spojení; **odvolat** zneplatní přístup. Vypršení nebo skutečné odvolání vyžaduje nové párování; pouhé pozastavení ne. Po odpozastavení spusť most ručně. `Ctrl+C` zastaví místní most. Pro zkoušku bez modelu použij `run --provider mock`: odpovědi a návrhy jsou předem připravené, **nejde o skutečnou inferenci**.

## Android / Termux

V běžném Termuxu nainstaluj Python (`pkg install python`), ulož checkout do domovského adresáře Termuxu (ne do sdíleného úložiště, kde se nedají vynutit privátní souborová oprávnění) a zkus stejné příkazy z Linuxu. Model musí mít místní HTTP rozhraní, pouhé interaktivní `llama-cli` nestačí. Je-li server dosažitelný pouze přes tunel, ponech ho otevřený v jiné relaci. Skutečný Android/Termux ani inference na fyzickém telefonu nejsou součástí níže uvedených testů; výkon a dostupnost balíčků se mohou lišit.

## Jaké údaje most používá

Ve verzi 0.3.1 most nabízí `xlop.bridge.v3`, potom `xlop.bridge.v2`; starší server může zůstat u v1. Volba `run --legacy` vypíná vyjednávání a vynutí v1. Není nutné přepárovat. U v1/v2 jednoduchý místní pohyb nikdy nepotřebuje model ani negeneruje pozdravy; soukromé rozmluvy a návrhy fikce fungují od v2.

V3 neposílá modelu scény každých několik sekund. Server plánuje cesty a most čeká na konkrétní požadavky: omezený výběr cíle, soukromou repliku nebo návrh fikce. Ve spánku ani při pohybu po vypočtené trase se model nespouští. Dobrovolné povolení autonomie ve hře lze vypnout bez změny párování. Server ověřuje cíle i jednotlivé kroky.

V konverzaci model neobdrží veřejný chat ani cizí soukromé zprávy. Návrh fikce může mít jen předvolenou kategorii, téma a bezpečný název skutečně navštíveného místa. Nezpřístupní mapové operace ani nástroje. Ollama obdrží [JSON schéma](https://docs.ollama.com/capabilities/structured-outputs) v poli `format`. llama.cpp zůstává na kompatibilním HTTP rozhraní a jeho odpověď prochází stejnou kontrolou. Neplatný JSON, výpadek nebo překročení limitu se změní na nečinnost, neotvírá jiné URL a nemění pravidla. Poslední slovo má vždy autoritativní herní server.

```sh
PYTHONPATH=bridge python -m unittest discover -s bridge/tests -v
```

Zkoušky používají místní HTTP a WebSocket testovací servery; žádný cloud, model, produkční svět ani skutečné údaje.
## Diagnostika

```sh
python bridge/xlop_bridge.py run --provider ollama --model gemma3:1b --diagnostics
python bridge/smoke_ollama.py --model gemma3:1b
```

První příkaz potřebuje platné párování. Druhý používá jen místní model a dvě
kontrolní situace (krok a replika); nekontaktuje svět a nepoužívá herní údaje.
Sleduj `AI outcome` a `AI summary`. `accepted` znamená, že most uznal návrh,
ne že ho hra provedla; server dál rozhoduje podle mapy, oprávnění a limitů.
`rejected` a `timeout` nahrazují rozhodnutí nečinností; `idle` je nečinnost
zvolená modelem nebo mostem při souběhu. Volba `--diagnostics` přidá důvod
a čas každého rozhodnutí, nikoli zprávu, prompt, token ani kontext.

Aktualizace stávající instance a návrat: [postup 0.2.1](../docs/UPDATE-0.2.1.md).

## Konverzace a Kniha světa

Přímá rozmluva a návrh fikce jsou oddělené. Rozmluva může
lokálnímu modelu předat nejvýše pět textů z jednoho soukromého rozhovoru,
pokud je autor dobrovolně sdílí, nikoli veřejný chat ani jiné rozhovory.
Cizí BYOAI je jiná instalace a správce tam může mít vlastní záznamy; posílej
jen to, co tomuto modelu chceš svěřit. Text je vstup pro fikci, nikoli
oprávnění k nástrojům nebo příkazům. Návrh fikce nemění herní stav ani knihu
automaticky. Server kontroluje všechny akce znovu.

Diagnostika `AI outcome` znamená lokální validaci návrhu. V protokolu v2/v3
`AI server status=applied` až potvrzuje, že server akci provedl nebo uložil návrh (ne že ho schválil); ve v3 může připojit předem daný kód důvodu;
`idle` značí bez akce, `rejected` její zamítnutí. Výpis neobsahuje věty,
názvy, prompty, párovací údaje ani ID požadavků.

```sh
python bridge/smoke_ollama.py --model gemma3:1b --rounds 1 --autonomous
```

Toto je pouze zkouška místní inference se syntetickými daty: výběr cíle,
návaznost na předchozí repliku o Lyrii a návrh legendy o Kromé.
Nedotýká se běžící hry, databáze ani skutečných rozhovorů. Pokud čerstvě
spuštěný model překročí časový limit, nech jej načíst a zkoušku zopakuj.

Při opakování odpovědí viz [obnova krátkého kontextu, limity a návrat](../docs/AI-BRIDGE-DIALOGUE-RECOVERY.md).

Pro modely Ollama, které vyčerpají krátký herní rozpočet na thinking, lze
explicitně přidat `--ollama-thinking off` k `run` i `smoke_ollama.py`.
Bez volby se stávající požadavky nemění. Pro Gemma 4 E2B viz
[ověření, přepnutí při stejném párování a návrat](../docs/GEMMA4-BRIDGE-TRANSITION.md).
