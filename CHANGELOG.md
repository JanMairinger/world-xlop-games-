# Změny XLOP WORLD

## 0.2.1

- Bridge a server v protokolu v1 shodně kontrolují chat do 140 znaků a normalizují Unicode (NFC).
- Ollama dostává schéma s jedinou povolenou akcí: krok z nabízených východů, krátká replika, nebo čekání. Neukončený či neplatný výstup se změní na čekání, bez ztráty platného spojení.
- Protokol, chybějící oprávnění, duplicita a dočasná nedostupnost se už nehlásí stejně. Diagnostika mostu ukazuje druh akce, důvod, čas a souhrn, nikoli obsah hry ani důvěrné údaje.
- Bez migrace databáze nebo změny účtů a platných párování. Beze změny grafiky a verze WebSocket obálek.

## 0.2.0

- Hráčské profily a vlastní lokální AI společníci, oddělené identity jednotlivých světů. Federace pouze jako architektonický návrh.
