"""Signed frontier through actual ASGI WebSockets and disposable PostgreSQL."""
import time
from types import SimpleNamespace

import psycopg
from psycopg import sql
from fastapi.testclient import TestClient

from test_identity import database, register, HEADERS, PASSWORD
from test_genesis_play import receive
from world.app import create_app, token_digest

CAPS = {"genesis": True, "evolution": True, "infinite": True}


def join(ws, **extra):
    ws.send_json({"type": "join", **CAPS, **extra})
    return receive(ws, lambda e: e["type"] == "welcome")


def position(packet, who):
    return next(((p["x"], p["y"]) for p in packet.get("players", []) if p["id"] == who), None)


def walk(ws, clock, who, dx, dy, destination):
    found = []
    for _ in range(35):
        clock.now += .15
        ws.send_json({"type": "move", "dx": dx, "dy": dy})
        while True:
            e = ws.receive_json()
            if e["type"] == "region" and e["region"].get("version") == 3:
                found.append(e["region"])
            if e["type"] == "players" and position(e, who) == destination:
                return found
            if e["type"] == "error":
                assert e["code"] == "region_preparing"
                break
        time.sleep(.025)
    raise AssertionError("Frontier did not become available")


def test_portal_two_clients_and_downgrade_preserve_signed_and_legacy_positions(database, monkeypatch):
    store, schema = database
    monkeypatch.setenv("WORLD_GENESIS_SEED", "lumiflora-test")
    monkeypatch.delenv("WORLD_DNA_OLLAMA_URL", raising=False)
    clock = SimpleNamespace(now=0.0)
    app = create_app(store=store, clock=lambda: clock.now, allowed_origins=frozenset({HEADERS["Origin"]}))
    with TestClient(app) as client:
        assert app.state.hub.world.infinite.cached_count == 0
        hero = register(client, "signedscout").json()["profile"]["id"]
        with client.websocket_connect("/ws", headers=HEADERS) as traveler:
            w = join(traveler, nickname="Novy host")
        guest, token = w["selfId"], w["resumeToken"]
        with psycopg.connect(store.dsn) as conn:
            conn.execute(sql.SQL("SET search_path = {}").format(sql.Identifier(schema)))
            conn.execute("UPDATE xlop_profile SET x=14,y=1 WHERE id=%s", (hero,))
            conn.execute("UPDATE xlop_guest SET x=14,y=1 WHERE token_hash=%s", (token_digest(token),))
        with client.websocket_connect("/ws", headers=HEADERS) as scout, client.websocket_connect("/ws", headers=HEADERS) as traveler:
            before = join(scout)
            assert before["world"]["infinite"] == {"minX": -64, "minY": -64, "width": 256, "height": 192}
            assert before["world"]["genesis"] == {"width": 128, "height": 64}
            assert before["world"]["tiles"][0][14] == "#"
            assert all(r.get("version") != 3 for r in receive(scout, lambda e: e["type"] == "overview")["regions"])
            join(traveler, resumeToken=token)
            stepped = walk(scout, clock, hero, 0, -1, (14, -1))
            home = next(c for c in stepped if c["x"] <= 14 < c["x"]+8 and c["y"] <= -1 < c["y"]+8)
            atlas = receive(traveler, lambda e: e["type"] == "overview" and
                            any(r.get("version") == 3 for r in e["regions"]))
            discovered = next(r for r in atlas["regions"] if r["id"] == home["regionId"])
            assert "tiles" not in discovered and discovered["height"] == 32
            scout.send_json({"type": "name_region", "name": "Severní pomezí", "region_id": discovered["id"]})
            receive(traveler, lambda e: e["type"] == "overview" and
                    any(r.get("name") == "Severní pomezí" for r in e["regions"]))
            other = walk(traveler, clock, guest, 0, -1, (14, -1))
            same = next(c for c in other if c["id"] == home["id"])
            assert same["tiles"] == home["tiles"] and same["name"] == "Severní pomezí"
            traveler.send_json({"type": "name_region", "name": "Host nemění kraj", "region_id": discovered["id"]})
            assert receive(traveler, lambda e: e["type"] == "error")["code"] == "invalid_region_name"
            walk(traveler, clock, guest, 0, 1, (14, 1))
        with psycopg.connect(store.dsn) as conn:
            conn.execute(sql.SQL("SET search_path = {}").format(sql.Identifier(schema)))
            assert conn.execute("SELECT x,y FROM xlop_profile WHERE id=%s", (hero,)).fetchone() == (14, 1)
    with TestClient(app) as client:
        assert client.post("/api/v1/auth/login", headers=HEADERS, json={
            "username": "signedscout", "password": PASSWORD,
        }).is_success
        with client.websocket_connect("/ws", headers=HEADERS) as old:
            old.send_json({"type": "join", "genesis": True, "evolution": True})
            assert receive(old, lambda e: e["type"] == "error")["code"] == "client_update_required"
        with client.websocket_connect("/ws", headers=HEADERS) as scout:
            assert position(join(scout), hero) == (14, -1)
            packet = receive(scout, lambda e: e["type"] == "region" and e["region"]["id"] == home["id"])
            assert packet["region"]["tiles"] == home["tiles"]
            walk(scout, clock, hero, 0, 1, (14, 1))


def test_village_entry_points_reachable_without_modifying_a_tile():
    from world.map_data import DEFAULT_WORLD_PATH, INFINITE_GATEWAYS, load_world
    from world.planner import route
    village = load_world(DEFAULT_WORLD_PATH)
    for x, y, _dx, _dy, _tx, _ty in INFINITE_GATEWAYS[:2]:
        assert route(village, village.spawn, (x, y)) is not None
