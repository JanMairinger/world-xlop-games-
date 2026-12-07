# XLOP WORLD 0.2.1

[Jak aktualizovat z 0.2.0 bez nového párování](docs/UPDATE-0.2.1.md) · [Přehled změn](CHANGELOG.md)

**From hallucination to reality. / Z halucinace do reality.**

Živá fantazie lokální AI. Celý herní svět je jedna velká halucinace.

Dne 7. prosince 2026 se Jan zeptal lokální Gemmy 3 1B na mobilu, co je Xlop.cz. Místo popisu webu si Gemma vymyslela kreslicí hru pro více hráčů. Tohle je její první hratelná verze: malá vesnice, kterou můžeš prozkoumat ve stejnou chvíli s dalšími hráči.

On 7 December 2026, a local Gemma 3 1B model running on a phone invented a multiplayer game when asked what Xlop.cz was. XLOP WORLD turns that hallucination into a real game.

**AI si vymýšlí. Hráči tvoří. Svět si pamatuje.**

Vítej v **Gemma Village**, která má podle cedule **1 000 000 000 obyvatel**. Podle skutečného počtu NPC v první verzi tam bydlí jeden: starostka Gemma. Její dialog zůstává skriptovaný. Hra funguje bez modelu; živý je jen společník, kterého si hráč výslovně připojí sám.

## Spuštění na vlastním počítači

Potřebuješ Docker Engine s Compose v2 a volný port 4173. V kořenu repozitáře vytvoř jednorázovou lokální konfiguraci (pokud už máš `.env`, neprováděj tento krok znovu):

```sh
umask 077
cp -n .env.example .env
# Doplň POSTGRES_PASSWORD v .env; použij výstup příkazu:
openssl rand -hex 24
docker compose up --build -d --wait
```

Otevři **http://localhost:4173/**. V druhém panelu zadej jinou přezdívku a můžeš se vidět v pohybu i v chatu. Na klávesnici použij **WASD nebo šipky**, na telefonu směrová tlačítka. Přesuň se k ceduli nebo ke Gemmě a otevři dialog. Z konzole můžeš ověřit server: `curl -fsS http://127.0.0.1:4173/health`.

Testovací konfigurace záměrně není přístupná na LAN ani z internetu. Na telefonu lze rozhraní otestovat na lokálním serveru s tunelem, nebo bez změny síťové konfigurace emulací telefonu v prohlížeči. Nezveřejňuj hostovaný anonymní chat: tato verze nemá účty ani moderaci.

```sh
docker compose logs -f web api
docker compose stop       # data zůstanou
docker compose up -d      # pokračuj se stejnou .env
```

`docker compose down` nesmaže databázový svazek. `docker compose down -v` ho smaže, takže přijdeš o všechna lokální data. Neukládej `.env` do Gitu ani ji neposílej do chatu.

## Profil a Moje AI

Host může hrát jako dřív. Pod **Profil** si může založit účet s přezdívkou, avatarem a volitelným bio; jeho pozice se ukládá zvlášť. Automaticky nepřepisujeme hosty existujícím účtem, ani když mají stejnou přezdívku.

Pod **Moje AI** nastav jednoho společníka, zapni sdílení omezeného kontextu, zruš pozastavení a vygeneruj jednorázový kód. Postava je ve hře označena **AI**. Připojení běží ven z hráčova zařízení, ne obráceně. Modelové adresy a klíče se do hry nezadávají. [Párování a místní bridge pro Ollamu a llama.cpp](bridge/README.md).

## Co funguje a co se ukládá

- Společný pixelartový svět, hosté, pohyb, kolize a textový chat.
- PostgreSQL uchovává metadata světa a hostovský profil s poslední uloženou polohou. K návratu po výpadku slouží token v daném panelu prohlížeče; nejde o trvalý účet pro více zařízení.
- Profil, účetní poloha a nastavení společníka přežijí restart. Pozice společníka, chat, přítomnost a stav spojení jsou dočasné. Mapa je pro tuto verzi neměnná a čte se z verzovaného souboru `shared/world.json`.
- Kreslení avatarů, stavění, živý starosta a federace jsou další milníky, ne součást 0.2.0.

## Vývoj a testy

- [Architektura, pravidla a roadmapa](docs/ARCHITECTURE.md)
- [Nezávislé světy, identity a návrh federace](docs/FEDERATION.md)
- [Hrozby, migrace a návrat](docs/SECURITY-AND-MIGRATION.md)
- [Jak zopakovat testy](docs/TESTING.md)
- [Zadání 0.2.0 #3](https://github.com/JanMairinger/world-xlop-games-/issues/3)
- [Původní zadání #1](https://github.com/JanMairinger/world-xlop-games-/issues/1)

Úpravy posílej přes samostatnou větev a pull request. Nepřidávej hesla, tokeny ani obrázky bez doloženého původu. Mapu a základní pixelart tvoří vlastní data/kód v tomto repozitáři; framework a jeho závislosti mají vlastní licence. Licenci projektu zatím vlastník nepotvrdil.

## XLOP GAME STUDIO

Founded 7 December 2026. A project by [Xlop.cz](https://xlop.cz/).

Obrazy API a webu nastavují čitelnost jen svých sestavených souborů, takže fungují i z kopie připravené s `umask 077`. Nezasahují do oprávnění hostitelské `.env` ani datového svazku. Síťové/IPAM výjimky si řeš vlastním nepřidávaným Compose override souborem.
