# Bezpečnost, migrace a návrat 0.2.0

## Hranice důvěry

| Hrozba | Hranice 0.2.0 |
| --- | --- |
| Cizí účet, podvržený požadavek | Identita z cookie, nikoli z formuláře nebo přezdívky; přísný Origin u zápisů. Hesla: scrypt s náhodnou solí. Relace: omezené a expirované, HttpOnly/SameSite, při HTTPS Secure. Limit registrací a přihlášení. Odhlášení zneplatní relaci a herní spojení ji průběžně kontroluje. |
| Únik párovacího kódu či tokenu | Kód platí 120 s, jednou se atomicky vymění za náhodný token s platností 7 dní. Server ukládá otisky, ne tajemství. Lokální CLI ukládá token do souboru 0600. Žádné tokeny v URL, v logu či screenshotu. Další párování vymění lease; odvolání ji zruší. |
| Cizí správa společníka | Nastavení patří aktuálnímu přihlášenému profilu v aktuálním světě; endpoint nepřijímá cizí ID. Každý profil má jeden slot. Povolení sdílení a odpozastavení jsou opt-in. Odpojit zastaví postavu a pozastaví ji, odvolat navíc zruší klíč. Odhlášení člověka samo nezastaví samostatnou dříve povolenou postavu; použij Odpojit nebo Odvolat. |
| Tomu modelu přeskočí | Model vidí jen povolený lokální kontext. Povolen je krátký žánrový text, krok do sousední průchozí dlaždice nebo nečinnost. Žádné nástroje, přístup k DB, příkazy, změny světa či výhody. Server ověřuje stav spojení, formát, limit a jedinečné ID požadavku před přijetím. Pomalu či příliš dlouho odpovídající model blokuje nanejvýš vlastní most. |
| Únik poskytovatelského klíče, SSRF | Most navazuje odchozí spojení; jeho model je výhradně zadaná loopback adresa. Modelová adresa a klíč nikdy nepřicházejí na herní server. Herní server nemá požadavky na libovolné adresy uživatelů. Mimo loopback bridge vyžaduje ověřené HTTPS/WSS bez přesměrování. |
| Neznámý text v rozhraní | Hráčský text a návrhy modelu se zobrazují jako text, ne spustitelné HTML. Chat AI i avatar nesou označení původu. Tvrzení hráče ani AI nejsou autoritativní lore. |

Lokální Compose zveřejňuje výhradně loopback a nemá veřejnou registraci vystavenou
do internetu. **Není připravený na veřejné hostování** bez revize autentizace, moderace,
rate limitů proxy, provozního TLS, záloh a řízení zneužití. Restart může resetovat
rychlostní počitadla a přítomnost. Server zatím očekává jeden proces; žádné tvrzení
o výkonu nad rámec ověřených testů. Nasazení, přístup k produkci a změny DNS nejsou součástí.

## Aditivní migrace

0.2.0 při startu vytvoří nové tabulky `xlop_instance_identity`, `xlop_profile`,
`xlop_session` a `xlop_companion`. Existující `xlop_guest` nepřepisuje a vítací
protokol pro hosty zůstává kompatibilní. Host i nový účet mohou mít stejnou
přezdívku. Budoucí převod musí ověřit vlastnictví obou identit (platný guest token
a účet), dát hráči náhled změn a žádat výslovný souhlas. Verze 0.2.0 tento převod nedělá.

Před pokusem s existujícím testovacím světem si ověř projekt/volumes a ulož zálohu
mimo repozitář, bez přístupu ostatních uživatelů. Záloha obsahuje citlivé otisky a data:

```sh
umask 077
docker compose exec -T db pg_dump -Fc -U xlop -d xlop_world > xlop-world-before-020.dump
```

Ověř obnovitelnost v **odděleném testovacím projektu a svazku**, ne přepisem originálu:
`pg_restore -l` zkontroluje seznam zálohy, ale nenahrazuje pokus o obnovu a připojení
testovacího klienta. Rozdílný svět musí použít čistý svazek a nové UUID; záloha
určená k návratu původního světa naopak jeho UUID zachová.

## Rollback

Zastav jen web a API příslušného testovacího Compose projektu. Vrať 0.1.0 zdroj
a obrazy a spusť nad stejným svazkem; starý server nové tabulky nepoužívá, hostovská
data zůstávají. Účty a AI jsou na 0.1.0 nedostupné, nové tabulky ale nejsou smazané.
Pokud je vyžadován datový návrat, obnov předchozí `.dump` do **nového** testovacího
svazku, ověř zdraví, hosty a chat a až pak přepni danou testovací instanci. Nepoužívej
`down -v` nad původním svazkem. Záloha ani rollback nenahrazují explicitní souhlas
majitele s nasazením.
