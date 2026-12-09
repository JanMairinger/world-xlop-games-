"""Preserve Genesis v1 terrain and history across a disposable 0.4.0 transition."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sys
import time

from websockets.sync.client import connect

from test_genesis import gateway_route
from test_imagination import PREFIX
from test_life import AUTONOMY, CHRONICLE, local_bridge, result, task
from test_isolation import safe_origin
from test_multiplayer import WS_URL, send, wait_message
from test_profiles_ai import AccountClient, BASE, PASSWORD, peer
from upgrade_031 import check as preserved_identity

NAME = "Stará Lyrijská stráž"
DELTAS = {"ArrowRight": (1, 0), "ArrowLeft": (-1, 0), "ArrowDown": (0, 1), "ArrowUp": (0, -1)}


def login(saved):
    assert saved["origin"] == BASE, "Wrong isolated world"
    owner = AccountClient()
    current = owner.success("POST", "/auth/login", {"username": saved["username"], "password": saved["password"]})
    assert current["profile"] == saved["profile"], "World identity or account changed"
    return owner


@contextmanager
def joined(owner, saved, evolution=False):
    with connect(WS_URL, origin=BASE, proxy=None,
                 additional_headers={"Cookie": owner.cookie_header()}, open_timeout=5) as ws:
        send(ws, type="join", genesis=True, **({"evolution": True} if evolution else {}))
        welcome = wait_message(ws, "welcome")
        assert welcome["selfId"] == saved["profile"]["id"]
        assert welcome["worldId"] == saved["profile"]["worldId"]
        yield ws, welcome


def walk(ws, welcome, steps, chunks):
    """Movement uses the normal rate limit and captures actual server packets."""
    for key, x, y in steps:
        dx, dy = DELTAS[key]
        send(ws, type="move", dx=dx, dy=dy)
        while True:
            packet = json.loads(ws.recv(timeout=5))
            if packet["type"] == "region":
                chunk = packet["region"]
                if 30 <= chunk["x"] < 64:
                    chunks[chunk["id"]] = chunk
            elif packet["type"] == "players":
                actor = peer(packet, welcome["selfId"])
                if actor is not None and (actor["x"], actor["y"]) == (x, y):
                    break
            elif packet["type"] == "error":
                raise AssertionError(f"Movement failed at {(x, y)}: {packet['code']}")
        time.sleep(.145)


def normalized(chunk):
    geometry = {key: chunk[key] for key in ("id", "path", "x", "y", "width", "height", "tiles", "center")}
    return hashlib.sha256(json.dumps(geometry, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def capture(path):
    owner = AccountClient()
    username, profile = owner.register("Profil z minulé verze")
    actor = owner.companion("Původní Gemma")["id"]
    lease = AccountClient().success("POST", "/bridge/exchange", {"code": owner.pair()}, origin=None)
    owner.success("PATCH", PREFIX + "/state", {"share": True, "remember": True})
    # Seed private memory, pending lore and a factual AI event via the v3
    # protocol in one bridge connection; no database setup is injected.
    with local_bridge(lease) as model:
        owner.success("POST", PREFIX + "/dialogue", {"actorId": actor, "text": "Jak se jmenuje kontinent?"})
        dialogue = task(model, "dialogue")
        assert result(model, dialogue, {"type": "chat", "text": "Kontinent se jmenuje Lyria."}) == "applied"
        owner.success("POST", PREFIX + "/lore", {"actorId": actor, "category": "legend", "topic": "lyria"})
        lore = task(model, "lore")
        assert result(model, lore, {"type": "lore", "category": "legend", "title": "Bajka",
                                    "text": "Kameny Lyrii nezapomněly."}) == "applied"
        owner.success("PUT", AUTONOMY, {"enabled": True})
        goal = task(model, "goal")
        assert result(model, goal, {"type": "goal", "goal_id": "rest"}) == "applied"
        owner.success("PUT", AUTONOMY, {"enabled": False})
    memory = owner.success("GET", PREFIX + "/memory")["entries"]
    lore = [entry for entry in owner.success("GET", PREFIX + "/lore")["entries"] if entry["actorId"] == actor]
    assert len(memory) == 2 and len(lore) == 1
    saved = {"username": username, "password": PASSWORD, "profile": profile, "actor": actor,
             "lease": lease, "memory": memory, "lore": lore, "origin": BASE}
    chronicle = [x for x in owner.success("GET", CHRONICLE)["entries"] if x["actor_id"] == saved["actor"]]
    assert len(chronicle) == 1 and chronicle[0]["kind"] == "rest"
    with joined(owner, saved) as (ws, welcome):
        assert welcome["world"].get("genesis") == {"width": 64, "height": 20}
        chunks = {}
        walk(ws, welcome, gateway_route(), chunks)
        first = next(c for c in chunks.values() if c["x"] == 30)
        send(ws, type="name_region", name=NAME, region_id=first["id"])
        named = wait_message(ws, "region", when=lambda p: p["region"].get("name") == NAME)["region"]
        chunks[named["id"]] = named
        walk(ws, welcome, [("ArrowRight", x, 11) for x in range(31, 63)], chunks)
        assert len(chunks) == 4, "Expected every v1 region"
        saved.update({
            "legacy_tiles": welcome["world"]["tiles"], "chronicle": chronicle,
            "position": [62, 11], "v1": {key: normalized(chunk) for key, chunk in chunks.items()},
            "named": named["id"],
        })
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as fixture:
        json.dump(saved, fixture)


def verify(path, evolution=False):
    preserved_identity(path, upgraded=False)
    saved = json.loads(path.read_text())
    owner = login(saved)
    before = [x for x in owner.success("GET", CHRONICLE)["entries"] if x["actor_id"] == saved["actor"]]
    assert before == saved["chronicle"], "The factual AI chronicle changed"
    with joined(owner, saved, evolution=evolution) as (ws, welcome):
        assert welcome["world"]["tiles"] == saved["legacy_tiles"], "Village tiles changed"
        assert welcome["world"]["genesis"] == ({"width": 128, "height": 64} if evolution else
                                                  {"width": 64, "height": 20})
        actor = peer(welcome, saved["profile"]["id"])
        assert [actor["x"], actor["y"]] == saved["position"], "Existing player position changed"
        chunks = {}
        walk(ws, welcome, [("ArrowLeft", x, 11) for x in range(61, 29, -1)], chunks)
        assert {key: normalized(chunk) for key, chunk in chunks.items()} == saved["v1"], "v1 terrain/IDs changed"
        assert chunks[saved["named"]]["name"] == NAME, "v1 canonical name changed"
        # Restore the original position via the public protocol for the next phase.
        walk(ws, welcome, [("ArrowRight", x, 11) for x in range(31, 63)], chunks)


if __name__ == "__main__":
    safe_origin(BASE)
    phase, arg = sys.argv[1:]
    path = Path(arg)
    if phase == "seed":
        capture(path)
    elif phase in {"upgrade", "rollback", "restored"}:
        verify(path, evolution=phase == "upgrade")
    else:
        raise SystemExit("Expected seed, upgrade, rollback or restored and a disposable fixture path")
    print(f"Genesis Evolution transition: {phase} OK")
