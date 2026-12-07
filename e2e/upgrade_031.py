"""Preserve an existing world, lease, private memory and moderated book across 0.3.1."""
import json
import os
from pathlib import Path
import sys

from test_imagination import PREFIX, enhanced, outcome, turn
from test_isolation import safe_origin
from test_profiles_ai import AccountClient, BASE, PASSWORD


def seed(path):
    owner = AccountClient()
    username, profile = owner.register("Profil z minulé verze")
    actor = owner.companion("Původní Gemma")["id"]
    lease = AccountClient().success("POST", "/bridge/exchange", {"code": owner.pair()}, origin=None)
    owner.success("PATCH", PREFIX + "/state", {"share": True, "remember": True})
    with enhanced(lease) as ws:
        owner.success("POST", PREFIX + "/dialogue", {"actorId": actor, "text": "Jak se jmenuje kontinent?"})
        assert outcome(ws, turn(ws, "dialogue"), {"type": "chat", "text": "Kontinent se jmenuje Lyria."}) == "applied"
        owner.success("POST", PREFIX + "/lore", {"actorId": actor, "category": "legend", "topic": "lyria"})
        assert outcome(ws, turn(ws, "lore"), {"type": "lore", "category": "legend", "title": "Bajka",
                                             "text": "Kameny Lyrii nezapomněly."}) == "applied"
    memory = owner.success("GET", PREFIX + "/memory")["entries"]
    lore = [entry for entry in owner.success("GET", PREFIX + "/lore")["entries"] if entry["actorId"] == actor]
    assert len(memory) == 2 and len(lore) == 1
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
        json.dump({"username": username, "password": PASSWORD, "profile": profile, "actor": actor, "lease": lease,
                   "memory": memory, "lore": lore, "origin": BASE}, file)


def check(path, upgraded):
    saved = json.loads(path.read_text())
    assert saved["origin"] == BASE, "Wrong isolated world"
    owner = AccountClient()
    logged_in = owner.success("POST", "/auth/login", {"username": saved["username"], "password": saved["password"]})
    assert logged_in["profile"] == saved["profile"], "World or account changed"
    actor = owner.success("GET", "/companion")["companion"]
    assert actor["id"] == saved["actor"] and actor["paired"]
    if upgraded:
        assert actor["autonomy_enabled"] is False
        assert owner.success("GET", "/chronicle")["entries"] == []
    with enhanced(saved["lease"]) as ws:
        assert outcome(ws, turn(ws, "scene"), {"type": "idle"}) == "idle"
    assert owner.success("GET", PREFIX + "/memory")["entries"] == saved["memory"]
    lore = [entry for entry in owner.success("GET", PREFIX + "/lore")["entries"] if entry["actorId"] == actor["id"]]
    if upgraded:
        assert all(entry.pop("source") == "requested" for entry in lore)
    assert lore == saved["lore"], "Book entry or moderation state changed"


if __name__ == "__main__":
    safe_origin(BASE)
    phase, state = sys.argv[1:]
    path = Path(state)
    if phase == "seed":
        seed(path)
    elif phase in {"upgrade", "rollback"}:
        check(path, phase == "upgrade")
    else:
        raise SystemExit("Expected seed, upgrade or rollback and the fixture path")
    print(f"0.3.1 transition: {phase} OK")
