"""Exact integrated-baseline fixture, replay, and verification on loopback only."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sys
import time

from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect

from test_infinite_play import north_route
from test_isolation import safe_origin
from test_multiplayer import WS_URL, send, wait_message
from test_profiles_ai import AccountClient, BASE, peer
from upgrade_031 import seed as seed_identity, check as check_identity
from upgrade_050 import DELTAS, login


@contextmanager
def joined(saved):
    account = login(saved)
    with connect(WS_URL, origin=BASE, proxy=None,
                 additional_headers={"Cookie": account.cookie_header()}, open_timeout=5) as ws:
        send(ws, type="join", genesis=True, evolution=True, infinite=True, civilization=True)
        welcome = wait_message(ws, "welcome")
        assert welcome["worldId"] == saved["profile"]["worldId"]
        assert welcome["selfId"] == saved["profile"]["id"]
        yield ws, welcome


def position(p, aid):
    player = peer(p, aid)
    return player and (player["x"], player["y"])


def advance(ws, aid, dx, dy, target):
    """Treat only an explicit preparation rejection as a reason to retry."""
    for _ in range(12):
        send(ws, type="move", dx=dx, dy=dy)
        while True:
            p = json.loads(ws.recv(timeout=5))
            if p["type"] == "players" and position(p, aid) == target:
                time.sleep(.15)
                return
            if p["type"] == "error":
                assert p["code"] == "region_preparing", p["code"]
                break
        time.sleep(.15)
    raise AssertionError("Signed gate never opened")


def normalized(chunk):
    stable = {key: value for key, value in chunk.items() if key not in {"name", "discovered"}}
    return hashlib.sha256(json.dumps(stable, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def arrival(ws, at=(14, -1), *, atlas=False):
    chunk = outline = None
    while chunk is None or (atlas and outline is None):
        p = json.loads(ws.recv(timeout=5))
        if p["type"] == "region":
            r = p["region"]
            if r.get("version") == 3 and r["x"] <= at[0] < r["x"] + 8 and r["y"] <= at[1] < r["y"] + 8:
                chunk = r
        elif p["type"] == "overview":
            outline = next((r for r in p["regions"] if r.get("version") == 3), None)
    return chunk, outline


def seed(state, terrain):
    from test_life import AUTONOMY, CHRONICLE, local_bridge, result, task

    seed_identity(state)
    saved = json.loads(state.read_text())
    aid = saved["profile"]["id"]
    owner = login(saved)
    for attempt in range(20):
        try:
            model = local_bridge(saved["lease"])
            break
        except InvalidStatus as exc:
            if exc.response.status_code != 409 or attempt == 19:
                raise
            time.sleep(.2)  # previous v2 fixture disconnect is asynchronous
    with model:
        owner.success("PUT", AUTONOMY, {"enabled": True})
        assert result(model, task(model, "goal"), {"type": "goal", "goal_id": "rest"}) == "applied"
        owner.success("PUT", AUTONOMY, {"enabled": False})
    assert any(r["kind"] == "rest" and r["actor_id"] == saved["actor"]
               for r in owner.success("GET", CHRONICLE)["entries"])
    with joined(saved) as (ws, welcome):
        for key, x, y in north_route():
            advance(ws, aid, *DELTAS[key], (x, y))
        advance(ws, aid, 0, -1, (14, -1))
        legacy = welcome["world"]["tiles"]
    with joined(saved) as (ws, welcome):
        assert position(welcome, aid) == (14, -1)
        chunk, region = arrival(ws, atlas=True)
        assert region and region["id"] == chunk["regionId"]
        send(ws, type="name_region", name="Severní Echo", region_id=region["id"])
        wait_message(ws, "overview", when=lambda p: any(r.get("name") == "Severní Echo" for r in p["regions"]))
        terrain.write_text(json.dumps({"legacy": legacy, "chunk": normalized(chunk), "regionId": chunk["regionId"]}))


def verify(state, terrain, enabled):
    check_identity(state, upgraded=False)
    saved, existing = json.loads(state.read_text()), json.loads(terrain.read_text())
    code, meta = AccountClient().request("GET", "/planet")
    if enabled:
        assert code == 200 and meta["worldId"] == saved["profile"]["worldId"]
        assert (meta["name"], meta["equatorialCircumferenceM"], meta["tileEdgeMm"]) == ("Echo", 480000, 250)
    else:
        assert code == 404
    aid = saved["profile"]["id"]
    with joined(saved) as (ws, welcome):
        assert position(welcome, aid) == (14, -1)
        assert welcome["world"]["tiles"] == existing["legacy"]
        chunk, _ = arrival(ws)
        assert chunk["regionId"] == existing["regionId"]
        assert normalized(chunk) == existing["chunk"] and chunk["name"] == "Severní Echo"
        advance(ws, aid, 0, 1, (14, 1))
        advance(ws, aid, 0, -1, (14, -1))


def mind_after_restore(state, terrain, *, start):
    """Reuse the original pairing lease, on the restored database only."""
    from mind_acceptance import mind, mind_bridge
    from test_life import AUTONOMY, CHRONICLE, result, task

    saved = json.loads(state.read_text())
    owner = login(saved)
    evidence = terrain.with_suffix(".mind")
    if start:
        assert mind(owner)["savedAt"] is None
        owner.success("PUT", AUTONOMY, {"enabled": True})
        for attempt in range(20):
            try:
                model = mind_bridge(saved["lease"])
                break
            except InvalidStatus as exc:
                if exc.response.status_code != 409 or attempt == 19:
                    raise
                time.sleep(.2)
        with model:
            # A pre-upgrade rest may still have its persisted cooldown.
            offer = task(model, "goal", timeout=65)
            assert "mind" in offer["context"]
            assert {"rest", "wait"} <= {choice["id"] for choice in offer["context"]["choices"]}
            assert result(model, offer, {"type": "goal", "goal_id": "rest"}) == "applied"
            owner.success("PUT", AUTONOMY, {"enabled": False})
        paused = mind(owner)
        assert paused["status"] == "paused" and paused["last"] == "rest" and paused["savedAt"]
        evidence.write_text(json.dumps(paused))
    else:
        verify(state, terrain, enabled=True)
        assert mind(owner) == json.loads(evidence.read_text())
        assert any(row["actor_id"] == saved["actor"] and row["kind"] == "rest"
                   for row in owner.success("GET", CHRONICLE)["entries"])


if __name__ == "__main__":
    safe_origin(BASE)
    phase, state_path, tile_path = sys.argv[1:]
    state, terrain = Path(state_path), Path(tile_path)
    if phase == "seed":
        seed(state, terrain)
    elif phase in {"baseline", "planet"}:
        verify(state, terrain, enabled=phase == "planet")
    elif phase in {"mind-start", "mind-restored"}:
        mind_after_restore(state, terrain, start=phase == "mind-start")
    else:
        raise SystemExit("Unknown isolated transition phase")
    print(f"Planet Genesis {phase}: world, memory, pairing, position, tile hash and gates preserved")
