"""Settlement and inventory regressions against isolated PostgreSQL 17."""
import asyncio
import uuid
from types import SimpleNamespace

from test_genesis_state import prepare, human
from test_identity import database
from world.civilization import Civilization
from world.genesis_state import GenesisState
from world.infinite import Infinite
from world.infinite_state import InfiniteState


def pickup(obj):
    return {"type": "civilization_pickup", "object_id": obj["id"], "request_id": str(uuid.uuid4())}


def test_discovery_concurrent_pickup_restart_and_replay(database, monkeypatch):
    store, _ = database
    monkeypatch.setattr("world.civilization.ACTION_BUDGET", 2)

    async def verify():
        identity = await prepare(store)
        await GenesisState(store, identity).initialize("civilization-test")
        engine = Infinite("civilization-test")
        state = InfiniteState(store, identity, engine)
        await state.initialize()
        civ = Civilization(state)
        await civ.initialize()
        region = engine.region_at(-1, 11)
        await state.ensure(region)
        async with await store.connect() as conn:
            first = await human(conn, identity.world_id)
            second = await human(conn, identity.world_id)
        a = SimpleNamespace(id=first, kind="human", x=-1, y=11)
        b = SimpleNamespace(id=second, kind="human", x=-1, y=11)
        guest = SimpleNamespace(id=str(uuid.uuid4()), kind="guest", x=-1, y=11)
        assert not (await civ.view(guest, admit=True))["settlement"]
        for player in (a, b):
            assert await state.move_position(player.id, player.kind, player.x, player.y)
            await state.record(region, player.id, player.kind)
        results = await asyncio.gather(civ.view(a, admit=True), civ.view(b, admit=True))
        assert results[0] == results[1]
        settlement = results[0]["settlement"]
        assert settlement["version"] == 1
        assert settlement["buildings"] and settlement["paths"]
        obj = results[0]["objects"][0]
        assert await civ.change(a, pickup(obj)) == "object_distance"
        for player in (a, b):
            player.x, player.y = (obj["x"], obj["y"])
            assert await state.move_position(player.id, "human", player.x, player.y)
        assert await civ.change(guest, pickup(obj)) == "object_auth"
        invalid = pickup(obj) | {"x": obj["x"]}
        assert await civ.change(a, invalid) == "invalid_object"
        req_a, req_b = pickup(obj), pickup(obj)
        attempts = await asyncio.gather(civ.change(a, req_a), civ.change(b, req_b))
        assert sorted(attempts, key=lambda x: x is not None) == [None, "object_distance"]
        winner, loser = (a, b) if attempts[0] is None else (b, a)
        successful_pickup = req_a if winner is a else req_b
        assert (await civ.view(winner))["inventory"] == [{"kind": obj["kind"], "count": 1}]
        assert (await civ.view(loser))["inventory"] == []
        assert (await civ.view(guest))["inventory"] == []
        assert obj not in (await civ.view(guest))["objects"]

        restarted_state = InfiniteState(store, identity, Infinite("civilization-test"))
        await restarted_state.initialize()
        restarted = Civilization(restarted_state)
        await restarted.initialize()
        assert (await restarted.view(winner, admit=True))["settlement"] == settlement
        assert (await restarted.view(winner))["inventory"] == [{"kind": obj["kind"], "count": 1}]
        req_drop = {"type": "civilization_drop", "kind": obj["kind"], "request_id": str(uuid.uuid4())}
        assert await restarted.change(loser, req_drop) == "object_missing"
        assert await restarted.change(winner, req_drop) is None
        assert await restarted.change(winner, req_drop) is None
        assert await restarted.change(winner, successful_pickup) is None
        assert (await restarted.view(winner))["inventory"] == []
        assert await restarted.change(winner, pickup(obj)) == "object_budget"
        assert obj in (await restarted.view(guest))["objects"]
        async with await store.connect() as conn:
            rows = await conn.execute("SELECT action,count(*) FROM xlop_civ_event GROUP BY action")
            assert dict(await rows.fetchall()) == {"settlement": 1, "pickup": 1, "drop": 1}
            result = await conn.execute("SELECT used FROM xlop_civ_budget WHERE world_id=%s", (identity.world_id,))
            assert await result.fetchone() == (2,)

    asyncio.run(verify())


def test_websocket_capability_and_private_inventory(database, monkeypatch):
    from fastapi.testclient import TestClient
    from test_genesis_play import receive
    from test_identity import HEADERS, register
    from test_infinite_play import CAPS
    from world.app import create_app

    store, _ = database
    monkeypatch.setenv("WORLD_GENESIS_SEED", "civilization-ws")
    monkeypatch.delenv("WORLD_DNA_OLLAMA_URL", raising=False)
    clock = SimpleNamespace(now=0.0)
    app = create_app(store=store, clock=lambda: clock.now, allowed_origins=frozenset({HEADERS["Origin"]}))

    with TestClient(app) as client:
        who = register(client, "civilizationscout").json()["profile"]["id"]

        async def seed():
            hub = app.state.hub
            state = hub.infinite.state
            region = state.engine.region_at(14, -1)
            assert await state.ensure(region)
            assert await state.move_position(who, "human", 14, -1)
            await state.record(region, who, "human")
            fixture = SimpleNamespace(id=who, kind="human", x=14, y=-1)
            payload = await hub.civilization.view(fixture, admit=True)
            obj = payload["objects"][0]
            assert await state.move_position(who, "human", obj["x"], obj["y"])
            return obj

        obj = client.portal.call(seed)
        caps = CAPS | {"civilization": True}
        with client.websocket_connect("/ws", headers=HEADERS) as scout, client.websocket_connect(
            "/ws", headers=HEADERS
        ) as guest:
            scout.send_json({"type": "join", **caps})
            receive(scout, lambda e: e["type"] == "welcome")
            first = receive(scout, lambda e: e["type"] == "civilization")
            assert obj in first["objects"] and not first["inventory"]
            guest.send_json({"type": "join", "nickname": "Local explorer", **caps})
            receive(guest, lambda e: e["type"] == "welcome")
            assert receive(guest, lambda e: e["type"] == "civilization")["region"] is None
            guest.send_json(pickup(obj))
            assert receive(guest, lambda e: e["type"] == "error")["code"] == "object_auth"
            scout.send_json(pickup(obj))
            taken = receive(scout, lambda e: e["type"] == "civilization")
            assert obj not in taken["objects"] and taken["inventory"] == [{"kind": obj["kind"], "count": 1}]
        with client.websocket_connect("/ws", headers=HEADERS) as old:
            old.send_json({"type": "join", **CAPS})
            assert receive(old, lambda e: e["type"] == "welcome")["selfId"] == who
            old.send_json(pickup(obj))
            assert receive(old, lambda e: e["type"] == "error")["code"] == "unknown_message"


def test_inspect_validates_server_position_rate_and_plan_identity(database, monkeypatch):
    from fastapi.testclient import TestClient
    from test_genesis_play import receive
    from test_identity import HEADERS, register
    from test_infinite_play import CAPS
    from world.app import create_app

    store, _ = database
    # Region DNA also depends on the world UUID. Reuse the known northern
    # settlement fixture instead of asking a random world to contain a building.
    monkeypatch.setenv("WORLD_GENESIS_SEED", "fixture")
    monkeypatch.delenv("WORLD_DNA_OLLAMA_URL", raising=False)

    async def pin_world():
        await prepare(store)
        async with await store.connect() as conn:
            await conn.execute("""
                UPDATE xlop_instance_identity SET namespace_id=%s WHERE map_id='gemma-village'
            """, ("213fb84e-f282-4bc4-a105-32af1cbe6ecc",))

    asyncio.run(pin_world())
    clock = SimpleNamespace(now=0.0)
    app = create_app(store=store, clock=lambda: clock.now, allowed_origins=frozenset({HEADERS["Origin"]}))

    with TestClient(app) as client:
        who = register(client, "buildingscout").json()["profile"]["id"]

        async def seed():
            hub = app.state.hub
            state = hub.infinite.state
            region = state.engine.region_at(14, -1)
            assert await state.ensure(region)
            assert await state.move_position(who, "human", 14, -1)
            await state.record(region, who, "human")
            fixture = SimpleNamespace(id=who, kind="human", x=14, y=-1)
            payload = await hub.civilization.view(fixture, admit=True)
            building = payload["settlement"]["buildings"][0]
            assert uuid.UUID(building["id"]).version == 5
            outside, _ = await hub.civilization.inspect_building(
                fixture, {"type": "civilization_inspect", "building_id": building["id"]},
            )
            assert outside == "building_distance"
            assert await state.move_position(who, "human", building["x"], building["y"])
            return building, region.id

        building, region = client.portal.call(seed)
        caps = CAPS | {"civilization": True}
        look = {"type": "civilization_inspect", "building_id": building["id"]}
        with client.websocket_connect("/ws", headers=HEADERS) as scout:
            scout.send_json({"type": "join", **caps})
            receive(scout, lambda e: e["type"] == "welcome")
            view = receive(scout, lambda e: e["type"] == "civilization")
            assert building in view["settlement"]["buildings"]
            for payload, expected in ((look | {"x": building["x"]}, "invalid_building"),
                                      (look | {"building_id": "bad"}, "invalid_building"),
                                      (look | {"building_id": str(uuid.uuid5(uuid.NAMESPACE_URL, "other"))},
                                       "building_distance")):
                scout.send_json(payload)
                assert receive(scout, lambda e: e["type"] == "error")["code"] == expected
            for _ in range(2):
                scout.send_json(look)
                result = receive(scout, lambda e: e["type"] == "civilization_building")
                assert set(result) == {"type", "region", "building_id", "label", "text"}
                assert result["region"] == region and result["building_id"] == building["id"]
            scout.send_json(look)
            assert receive(scout, lambda e: e["type"] == "error")["code"] == "building_rate"
            clock.now += 10.1
            scout.send_json(look)
            assert receive(scout, lambda e: e["type"] == "civilization_building")["building_id"] == building["id"]
        async def snapshot():
            async with await store.connect() as conn:
                return await (await conn.execute("SELECT action FROM xlop_civ_event")).fetchall()
        assert client.portal.call(snapshot) == [("settlement",)]
