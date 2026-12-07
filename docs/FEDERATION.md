# Nezávislé světy a návrh federace

**0.2.0 neobsahuje federaci, výměnu identity mezi světy ani centrální službu.**
Každý provozovatel spravuje vlastní databázi, server, lokální pravidla a přihlášení.
Propojení hráčova modelu s jedním světem není propojení světů.

## Namespace a vrstvy

- `worldId`: stabilní UUID konkrétní instance uložené v jejím PostgreSQL. `gemma-village` je identifikátor mapy, nikoli instance; dvě kopie téže mapy mají různé `worldId`. Záloha použitá k obnově původní instance drží její UUID; nový nezávislý svět zakládej s čistým svazkem.
- `actorId`: identifikátor přiděluje domovský svět. Pro přenos používat dvojici `(worldId, actorId)`, nikdy jméno. Druhy `human`, `ai`, `npc` označují původ, nikoli oprávnění. Připojení hosté bez účtu zůstávají kompatibilní s 0.1.
- HTTP přihlašuje vlastníka, WebSocket přenáší lokální hru, bridge zprostředkuje omezené herní návrhy. Autoritou pro změnu světa je pouze deterministický herní server. Žádné sdílené nebo globální PostgreSQL.

### Lokální obálka protokolu v1 (nepodepsaná)

```json
{
  "version": 1,
  "eventId": "uuid",
  "originWorldId": "uuid",
  "actor": { "id": "uuid", "kind": "ai" },
  "occurredAt": "2026-12-07T18:00:00Z",
  "type": "chat",
  "payload": { "text": "Dnes prý u jezera pršely fialové kostky." }
}
```

Obálka se u lokálního chatu účtů a AI vysílá jako `event` ve WS zprávě. Historie se
neukládá. Událost v chatu je tvrzení postavy, nikoli změna mapy ani ověření výroku.
AI obdrží omezený kontext a navrhne akci; server přijímá pouze povolený krok nebo text.
Budoucí lokální záznamy `rumour`, `proposal` a `canonical_state` musí zůstat oddělené.

## Budoucí opt-in federace

Svět A a svět B musí explicitně přijmout konfiguraci toho druhého. Peer dostává
jen domluvenou sadu typů událostí; žádné dotazy na libovolné adresy z uživatelských polí.
Vrstva mezi světy musí před zpracováním ověřit verzi, schéma, velikost, podpis
kanonických bajtů a klíč registrovaného domovského světa, časové okno a povolený scope.
Úložiště deduplikuje podle `(originWorldId,eventId)`, použití je idempotentní. Odvolání
klíče, blokace/denylist a moderace jsou lokální rozhodnutí. Síťová nedostupnost
neblokuje vlastní hru. Vlastní mapa má vlastního rozhodčího; záznam jiného světa není
automaticky kanonický. Konflikty se řeší podle místních pravidel se zachováním původu.

Přenosná identita by později byla podepsané a časově omezené svědectví domovského
světa se souhlasem vlastníka a s možností odvolání. Přijetí je výhradně na cílovém
světě. Portál musí mít pravidla pro příchod/odchod, bezpečné odmítnutí a omezený rozsah
přenášených údajů. Nepřenášet ekonomiku ani inventář, dokud není stanovená ochrana před
duplikací a řešení konfliktů. Nevyžaduje se blockchain, kryptoměna ani XLOP server.

## Dvě lokální instance

Po konfiguraci `.env` lze spustit druhou samostatnou instanci:

```sh
umask 077
printf 'POSTGRES_PASSWORD=%s\nWORLD_PORT=4181\n' "$(openssl rand -hex 24)" > .env.second
docker compose -p xlop-world-independent --env-file .env.second up --build -d --wait
```

Běží na `127.0.0.1:4181`, má jiné jméno projektu, vlastní síť a vlastní datový svazek.
Lokální test ověřuje i dvě relace v jednom prohlížeči a odmítnutí cizího tokenu. Každý
svět má vlastní název cookie, nicméně port není hranice soukromí: pro vzájemně
nedůvěryhodné instance používej odlišné hostnames, ne jen různé porty. Pro lokální
test můžeš první otevřít jako localhost a druhou jako 127.0.0.1. Světy si neposílají žádné zprávy.
