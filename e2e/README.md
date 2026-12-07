# Akceptační testy XLOP WORLD

Z kořene repozitáře s lokálním Compose prostředím v běhu:

```sh
python -m pip install -r e2e/requirements.txt
python -m playwright install chromium
XLOP_E2E_RESTART="docker compose restart api" python -m unittest discover -s e2e -v
```

Test otevře dva nezávislé Chromium kontexty (desktop a emulovaný dotykový
mobil). Ověří oba směry pohybu a chatu, bezpečné zobrazení prostého textu,
odpojení hráče, odmítnutí neplatných kroků, kolize mapy a omezení chatu.
Zároveň porovná herní identitu a poslední dlaždici po novém připojení.
Parametr `XLOP_E2E_RESTART` dovolí restart výhradně v testovacím prostředí;
bez něj je zkouška restartu explicitně přeskočena. Compose zachovává volume,
takže test po restartu API ověřuje data mimo paměť procesu.

Volitelně `XLOP_E2E_URL` (jen lokální HTTP, výchozí
`http://127.0.0.1:4173`), `XLOP_E2E_CHROMIUM` pro cestu k existujícímu
Chromiu a `XLOP_E2E_ARTIFACTS` pro výstupní adresář. Výchozí
`e2e/artifacts/` obsahuje snímky desktopu a mobilu, CI je přiloží k běhu.
