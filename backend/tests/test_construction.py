"""Automatic real construction over the paired v3 wire with no player connection."""
import asyncio
import json
import os
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from test_companions import config, exchange, pair
from test_identity import HEADERS, database, register
from world.app import create_app
from world.companions import BRIDGE_V3


async def seed_settlement(hub, store, who):
    state = hub.infinite.state
    from world.map_data import INFINITE_GATEWAYS
    for _, _, _, _, x, y in INFINITE_GATEWAYS:
        region = state.engine.region_at(x, y)
        assert await state.ensure(region)
        assert await state.move_position(who, "human", x, y)
        await state.record(region, who, "human")
        fixture = SimpleNamespace(id=who, kind="human", x=x, y=y)
        view = await hub.civilization.view(fixture, admit=True)
        if view["settlement"]:
            async with await store.connect() as conn:
                plot = await anext(hub.civilization.builder._plots(
                    conn, region.id, view["settlement"], set(),
                ), None)
            if plot is not None:
                assert view["settlement"]["buildings"] and not hub.connected
                return fixture, view
    raise AssertionError("Synthetic world could not produce a settlement")


@pytest.mark.parametrize("decision", ["build_well", "disabled"])
def test_autonomous_construction_is_bounded_and_persistent(database, monkeypatch, decision):
    store, _ = database
    monkeypatch.setenv("WORLD_GENESIS_SEED", "build-test")
    monkeypatch.delenv("WORLD_DNA_OLLAMA_URL", raising=False)
    monkeypatch.delenv("WORLD_AUTOBUILD_ACTOR_ID", raising=False)
    origin = frozenset({HEADERS["Origin"]})
    app = create_app(store=store, allowed_origins=origin)

    with TestClient(app) as client:
        who = register(client, "frontierscout").json()["profile"]["id"]
        actor = config(client, name="Gemma", model="gemma3:1b", paused=False,
                       sharing=True).json()["companion"]["id"]
        route = "/api/v1/companion/autonomy"
        assert client.put(route, json={"enabled": True}, headers=HEADERS).is_success
        code = pair(client)
        cookies = dict(client.cookies)
        client.cookies.clear()
        token = exchange(client, code).json()["token"]
        hub = app.state.hub
        assert hub.civilization.builder.actor is None  # disabled by default
        hub.civilization.builder.actor = actor  # synthetic equivalent of server configuration

        fixture, before = client.portal.call(seed_settlement, hub, store, who)
        auth = {"Authorization": f"Bearer {token}"}
        with client.websocket_connect("/api/v1/bridge", headers=auth, subprotocols=[BRIDGE_V3]) as ws:
            proposal = ws.receive_json()
            assert proposal["mode"] == "goal"
            assert {c["id"] for c in proposal["context"]["choices"]} == {"build_house", "build_well", "rest"}
            if decision == "disabled":
                client.cookies.update(cookies)
                assert client.put(route, json={"enabled": False}, headers=HEADERS).is_success
            action = {"type": "goal", "goal_id": "build_well"}
            if decision != "disabled" and os.getenv("XLOP_TEST_CONSTRUCTION_GEMMA") == "1":
                from xlop_bridge import _wire_packet, propose
                context = _wire_packet(json.dumps(proposal), 3)[2]
                action = asyncio.run(propose(
                    context, "ollama", "http://127.0.0.1:58129", "gemma3:1b", None, focus="goal",
                ))
                assert action.get("goal_id") in {"build_house", "build_well"}, action
            ws.send_json({"type": "proposal", "requestId": proposal["requestId"], "action": action})
            result = ws.receive_json()
            assert result["status"] == ("rejected" if decision == "disabled" else "applied")

        after = client.portal.call(hub.civilization.view, fixture)
        expected = 0 if decision == "disabled" else 1
        assert len(after["settlement"]["buildings"]) == len(before["settlement"]["buildings"]) + expected
        assert after["objects"] == before["objects"] and after["inventory"] == before["inventory"]
        assert after["settlement"]["paths"] == before["settlement"]["paths"]
        assert not hub.connected
        if expected:
            assert after["settlement"]["buildings"][-1]["kind"] == action["goal_id"].removeprefix("build_")
            extra = after["settlement"]["buildings"][-1]
            fixture.x, fixture.y = extra["x"], extra["y"]
            assert hub.world.passable(fixture.x, fixture.y)
            looking = {"type": "civilization_inspect", "building_id": extra["id"]}
            error, detail = client.portal.call(hub.civilization.inspect_building, fixture, looking)
            assert error is None and detail["label"] in ("Studna", "Dům")

    restarted = create_app(store=store, allowed_origins=origin)
    with TestClient(restarted) as client:
        entries = client.get("/api/v1/chronicle", headers=HEADERS).json()["entries"]
        assert len([e for e in entries if e["kind"] == "construction"]) == expected
        assert client.portal.call(restarted.state.hub.civilization.view, fixture) == after


@pytest.mark.parametrize("first", ["drop", "construction"])
def test_construction_and_drop_cannot_share_a_new_building_tile(database, monkeypatch, first):
    store, _ = database
    monkeypatch.setenv("WORLD_GENESIS_SEED", "build-test")
    monkeypatch.delenv("WORLD_DNA_OLLAMA_URL", raising=False)
    monkeypatch.delenv("WORLD_AUTOBUILD_ACTOR_ID", raising=False)
    app = create_app(store=store, allowed_origins=frozenset({HEADERS["Origin"]}))

    with TestClient(app) as client:
        who = register(client, "frontierscout").json()["profile"]["id"]
        actor = config(client, name="Gemma", model="gemma3:1b", paused=False,
                       sharing=True).json()["companion"]
        assert client.put("/api/v1/companion/autonomy", json={"enabled": True}, headers=HEADERS).is_success
        code = pair(client)
        client.cookies.clear()
        assert exchange(client, code).is_success
        hub = app.state.hub
        builder = hub.civilization.builder
        builder.actor = actor["id"]
        actor["worldId"] = str(builder.world)
        fixture, _ = client.portal.call(seed_settlement, hub, store, who)

        async def exercise():
            offer = await builder.offer(actor, set())
            assert offer is not None
            fixture.x, fixture.y = offer.x, offer.y
            assert await hub.infinite.state.move_position(who, "human", fixture.x, fixture.y)
            item = uuid.uuid4()
            async with await store.connect() as conn:
                await conn.execute("""
                    INSERT INTO xlop_civ_object (world_id,id,region_id,kind,x,y,owner_id)
                    VALUES (%s,%s,%s,'river_stone',%s,%s,%s)
                """, (builder.world, item, offer.region, offer.x, offer.y, who))
            request_id = str(uuid.uuid4())
            drop = {"type": "civilization_drop", "request_id": request_id, "kind": "river_stone"}
            if first == "drop":
                assert await hub.civilization.change(fixture, drop) is None
                assert not await builder.construct(actor, offer, "build_well", set())
            else:
                assert await builder.construct(actor, offer, "build_well", set())
                assert await hub.civilization.change(fixture, drop) == "object_building"
            async with await store.connect() as conn:
                saved = await (await conn.execute("""
                    SELECT owner_id::text,x,y FROM xlop_civ_object WHERE world_id=%s AND id=%s
                """, (builder.world, item))).fetchone()
                event = await (await conn.execute("""
                    SELECT action FROM xlop_civ_event WHERE world_id=%s AND id=%s
                """, (builder.world, request_id))).fetchone()
                overlay = await builder.overlay(conn, offer.region)
                if first == "drop":
                    assert saved == (None, offer.x, offer.y)
                    assert event == ("drop",) and not overlay
                else:
                    assert saved == (who, offer.x, offer.y)
                    assert event is None and overlay == [{"kind": "well", "x": offer.x, "y": offer.y}]

        client.portal.call(exercise)
        entries = client.get("/api/v1/chronicle", headers=HEADERS).json()["entries"]
        assert len([e for e in entries if e["kind"] == "construction"]) == (first == "construction")
