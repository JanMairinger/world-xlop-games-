"""Genesis over the app's public join/move protocol with a disposable DB."""
from types import SimpleNamespace
import psycopg
from psycopg import sql
from fastapi.testclient import TestClient

from test_identity import database, register, HEADERS, PASSWORD
from world.app import create_app
from world.genesis import GATE_Y, Genesis
from world.map_data import DEFAULT_WORLD_PATH, load_world
from world.planner import choices, route


def receive(ws, pred):
    for _ in range(20):
        event = ws.receive_json()
        if pred(event):
            return event
    raise AssertionError("Expected bounded protocol event missing")


def move(ws, clock, x, direction):
    clock.now += .2
    ws.send_json({"type": "move", "dx": direction, "dy": 0})
    return receive(ws, lambda e: e["type"] == "players" and any(p["x"] == x for p in e["players"]))


def test_join_cross_discover_name_rejoin_and_legacy(database, monkeypatch):
    store, schema = database
    monkeypatch.setenv("WORLD_GENESIS_SEED", "lyria-demo")
    clock = SimpleNamespace(now=0.0)
    app = create_app(store=store, clock=lambda: clock.now, allowed_origins=frozenset({HEADERS["Origin"]}))
    with TestClient(app) as client:
        profile = register(client, "genesistester").json()["profile"]
        # Set an initial fixture just inside the original gate; the crossing
        # and all later changes use only authorized gameplay messages.
        with psycopg.connect(store.dsn) as conn:
            conn.execute(sql.SQL("SET search_path = {}").format(sql.Identifier(schema)))
            conn.execute("UPDATE xlop_profile SET x=28,y=%s WHERE id=%s", (GATE_Y, profile["id"]))
        with client.websocket_connect("/ws", headers=HEADERS) as human, client.websocket_connect("/ws", headers=HEADERS) as guest:
            human.send_json({"type": "join", "genesis": True})
            welcome = human.receive_json()
            assert welcome["world"]["width"] == 30
            assert welcome["world"]["tiles"][GATE_Y][-1] == "="
            assert welcome["world"]["genesis"] == {"width": 64, "height": 20}
            preview = human.receive_json()["region"]
            assert preview["discovered"] is False
            guest.send_json({"type": "join", "nickname": "Novy host", "genesis": True})
            assert guest.receive_json()["type"] == "welcome"
            shared = guest.receive_json()["region"]
            assert shared == preview
            move(human, clock, 29, 1)
            clock.now += .2
            human.send_json({"type": "move", "dx": 1, "dy": 0})
            discovered = receive(human, lambda e: e["type"] == "region")["region"]
            assert discovered["discovered"] is True and discovered["tiles"] == preview["tiles"]
            assert receive(guest, lambda e: e["type"] == "region")["region"] == discovered
            guest.send_json({"type": "name_region", "name": "Neuloží se", "region_id": preview["id"]})
            assert receive(guest, lambda e: e["type"] == "error")["code"] == "invalid_region_name"
            human.send_json({"type": "name_region", "name": "Brána do Lyrie", "region_id": preview["id"]})
            assert receive(human, lambda e: e["type"] == "region")["region"]["name"] == "Brána do Lyrie"
    # Separate lifespan + a fresh request load the same persisted state.
    with TestClient(app) as client:
        assert client.post("/api/v1/auth/login", headers=HEADERS,
                           json={"username": "genesistester", "password": PASSWORD}).is_success
        with client.websocket_connect("/ws", headers=HEADERS) as websocket:
            websocket.send_json({"type": "join", "genesis": True})
            packet = websocket.receive_json()
            assert any(p["x"] == 30 and p["id"] == profile["id"] for p in packet["players"])
            assert websocket.receive_json()["region"]["name"] == "Brána do Lyrie"
        with client.websocket_connect("/ws", headers=HEADERS) as legacy:
            legacy.send_json({"type": "join", "nickname": "Stary klient"})
            world = legacy.receive_json()["world"]
            assert "genesis" not in world
            assert world["tiles"][GATE_Y][-1] == "#"


def test_ai_can_choose_and_reach_the_east_without_scanning_it_from_spawn():
    engine = Genesis("ai-local")
    world = load_world(DEFAULT_WORLD_PATH).with_genesis(engine)
    assert not any(c.id.startswith("g_") for c in choices(world, world.spawn))
    assert engine.cached_count == 0
    start = (28, GATE_Y)
    goal = next(site for site in choices(world, start) if site.id.startswith("g_"))
    path = route(world, start, goal.tile)
    assert path[0] == (29, GATE_Y) and path[-1] == goal.tile
    next_goal = next(site for site in choices(world, goal.tile) if site.id.startswith("g_"))
    assert next_goal.x > goal.x
