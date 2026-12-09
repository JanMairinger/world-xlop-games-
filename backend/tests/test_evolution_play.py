"""Public WebSocket frontier integration using disposable PostgreSQL."""
import time
from types import SimpleNamespace

import psycopg
from psycopg import sql
from fastapi.testclient import TestClient

from test_identity import database, register, HEADERS, PASSWORD
from test_genesis_play import receive
from world.app import create_app
from world.genesis import Genesis


def player(packet, who):
    return next((p for p in packet.get("players", []) if p["id"] == who), None)


def cross(ws, clock, profile_id, direction, x):
    for _ in range(25):
        clock.now += .2
        ws.send_json({"type": "move", "dx": direction, "dy": 0})
        event = receive(ws, lambda e: e["type"] == "error" or (
            e["type"] == "players" and (actor := player(e, profile_id)) and actor["x"] == x))
        if event["type"] == "players":
            return event
        assert event["code"] == "region_preparing"
        time.sleep(.025)
    raise AssertionError("bounded local fallback did not make the portal available")


def invite(client, name, evolution=True):
    context = client.websocket_connect("/ws", headers=HEADERS)
    ws = context.__enter__()
    ws.send_json({"type": "join", "nickname": name, "genesis": True} |
                 ({"evolution": True} if evolution else {}))
    return context, ws, ws.receive_json()


def test_v2_portal_dna_and_persistence_without_mutating_original(database, monkeypatch):
    store, schema = database
    monkeypatch.setenv("WORLD_GENESIS_SEED", "migration-demo")
    monkeypatch.delenv("WORLD_DNA_OLLAMA_URL", raising=False)
    clock = SimpleNamespace(now=0.0)
    app = create_app(store=store, clock=lambda: clock.now, allowed_origins=frozenset({HEADERS["Origin"]}))
    with TestClient(app) as owner:
        profile = register(owner, "frontierscout").json()["profile"]
        scout = profile["id"]
        with psycopg.connect(store.dsn) as conn:
            conn.execute(sql.SQL("SET search_path = {}").format(sql.Identifier(schema)))
            conn.execute("UPDATE xlop_profile SET x=62,y=11 WHERE id=%s", (scout,))
        with owner.websocket_connect("/ws", headers=HEADERS) as hero:
            hero.send_json({"type": "join", "genesis": True, "evolution": True})
            welcome = hero.receive_json()
            assert welcome["world"]["evolution"] is True
            assert welcome["world"]["gateway"] == {"x": 62, "y": 11}
            assert welcome["world"]["genesis"] == {"width": 128, "height": 64}
            v1 = receive(hero, lambda e: e["type"] == "region")["region"]
            assert v1["tiles"] == list(Genesis("migration-demo").chunk_at(62, 11).tiles)
            assert all(r["x"] < 64 for r in receive(hero, lambda e: e["type"] == "overview")["regions"])
            peer, watcher, new = invite(owner, "Druhy poutnik")
            older, legacy, old = invite(owner, "Stary poutnik", evolution=False)
            try:
                assert new["world"]["evolution"] is True
                assert old["world"]["genesis"] == {"width": 64, "height": 20}
                assert "evolution" not in old["world"]
                cross(hero, clock, scout, 1, 64)
                # The distant peer learns only the discovered outline and gets
                # no v2 terrain from this player's movement.
                seen = receive(watcher, lambda e: e["type"] == "overview" and
                               any(r["x"] >= 64 for r in e["regions"]))
                discovered = next(r for r in seen["regions"] if r["x"] >= 64)
                assert discovered["version"] == 2 and "tiles" not in discovered
                packet = receive(legacy, lambda e: e["type"] == "players" and not player(e, scout))
                assert all(p["x"] < 64 for p in packet["players"])
                # Movement received the local chunks before position; rejoin
                # below is a fresh wire snapshot that verifies their IDs.
                hero.send_json({"type": "name_region", "name": "Brána Aethelu", "region_id": discovered["id"]})
                named = receive(watcher, lambda e: e["type"] == "overview" and
                                any(r.get("name") == "Brána Aethelu" for r in e["regions"]))
                assert next(r for r in named["regions"] if r["id"] == discovered["id"])["width"] > 8
                cross(hero, clock, scout, -1, 62)
                cross(hero, clock, scout, 1, 64)
            finally:
                older.__exit__(None, None, None)
                peer.__exit__(None, None, None)
    with TestClient(app) as owner:
        token = owner.post("/api/v1/auth/login", headers=HEADERS,
                           json={"username": "frontierscout", "password": PASSWORD})
        assert token.is_success
        with owner.websocket_connect("/ws", headers=HEADERS) as hero:
            hero.send_json({"type": "join", "genesis": True, "evolution": True})
            welcome = hero.receive_json()
            assert welcome["worldId"] == profile["worldId"] and player(welcome, scout)["x"] == 64
            chunk = receive(hero, lambda e: e["type"] == "region" and e["region"].get("regionId"))["region"]
            assert chunk["regionId"] == discovered["id"] and chunk["name"] == "Brána Aethelu"
            assert chunk["width"] == chunk["height"] == 8
            assert all(len(row) == 8 for row in chunk["tiles"])
        with owner.websocket_connect("/ws", headers=HEADERS) as older:
            older.send_json({"type": "join", "genesis": True})
            assert older.receive_json()["code"] == "client_update_required"
