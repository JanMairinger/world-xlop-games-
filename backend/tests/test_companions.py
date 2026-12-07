import importlib.util
import json
import os
from pathlib import Path
import uuid
from contextlib import asynccontextmanager

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from world.companions import CompanionService, _safe_context, validate_proposal, validate_settings

ORIGIN = "http://127.0.0.1:4173"


@pytest.mark.parametrize("data", [
    {"name": "Gem", "model": "qwen", "endpoint": "https://example.test/"},
    {"name": "Gem", "model": "https://example.test/"},
    {"name": "Gem", "model": "qwen", "sharing": 1},
    {"name": "Gem\n", "model": "qwen"},
])
def test_config_refuses_urls_unknown_fields_and_wrong_types(data):
    with pytest.raises(ValueError):
        validate_settings(data, first=True)


@pytest.mark.parametrize("action", [
    {"type": "fetch", "url": "https://example.test/"},
    {"type": "chat", "text": "a" * 141},
    {"type": "chat", "text": "one\ntwo"},
    {"type": "move", "dx": True, "dy": 0},
    {"type": "move", "dx": 1, "dy": 1},
    {"type": "move", "dx": 1, "dy": 0, "x": 87},
    {"type": "idle", "command": "ignored"},
])
def test_proposals_cannot_execute_unregistered_actions(action):
    with pytest.raises(ValueError):
        validate_proposal({"type": "proposal", "requestId": "id", "action": action}, "id")


def test_bridge_and_world_chat_validation_agree_on_wire_v1():
    # Bridge is installable alone; parity here avoids adding a runtime import
    # dependency between the independent server and player packages.
    location = Path(__file__).resolve().parents[2] / "bridge" / "xlop_bridge.py"
    spec = importlib.util.spec_from_file_location("xlop_bridge_contract", location)
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    for value, expected in [
        ("x" * 140, "x" * 140), ("x" * 141, None), ("x" * 200, None),
        (" " + "x" * 138 + " ", "x" * 138), (" " + "x" * 140, None),
        ("🍄" * 140, "🍄" * 140), ("🍄" * 141, None),
        ("  Žár  ", "Žár"), ("é" * 140, "é" * 140),
        ("e\u0301" * 71, None), ("\u0344" * 71, None),  # NFC expands this character
        ("\tAhoj", None), ("A\u200dB", None), ("A\ud800B", None), ("  ", None),
    ]:
        proposal = {"type": "chat", "text": value}
        local = bridge.validated_action(json.dumps(proposal), {"exits": []})
        if expected is None:
            assert local == bridge.IDLE
            with pytest.raises(ValueError):
                validate_proposal({"type": "proposal", "requestId": "id", "action": proposal}, "id")
        else:
            assert local == {"type": "chat", "text": expected}
            assert local == validate_proposal({"type": "proposal", "requestId": "id", "action": proposal}, "id")


def test_context_projects_only_tile_and_cardinal_moves():
    assert _safe_context({
        "x": 4, "y": 2, "exits": [{"dx": 1, "dy": 0, "secret": "not returned"}, {"dx": 50, "dy": 0}],
        "privateChat": ["never forwarded"], "token": "never forwarded",
    }) == {"x": 4, "y": 2, "exits": [{"dx": 1, "dy": 0}]}


@pytest.fixture
def test_app():
    dsn = os.getenv("XLOP_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set XLOP_TEST_DATABASE_URL to use a disposable PostgreSQL.")
    schema = "companion_test_" + uuid.uuid4().hex
    ns, first, second = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    class Store:
        async def connect(self):
            return await psycopg.AsyncConnection.connect(dsn, options=f"-c search_path={schema}")

    class Identity:
        cookie_name = "demo_test_session"

        async def resolve(self, token):
            profile = {"a": first, "b": second}.get(token)
            return {"id": str(profile), "worldId": str(ns)} if profile else None

    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute(f"CREATE SCHEMA {schema}")
        db.execute(f"SET search_path TO {schema}")
        db.execute("CREATE TABLE xlop_profile (id uuid PRIMARY KEY)")
        db.execute("CREATE TABLE xlop_instance_identity (namespace_id uuid PRIMARY KEY)")
        db.execute("INSERT INTO xlop_profile VALUES (%s), (%s)", (first, second))
        db.execute("INSERT INTO xlop_instance_identity VALUES (%s)", (ns,))

    actions = []

    async def on_actor(actor, action):
        actions.append((actor["id"], action))
        if action["type"] in {"connect", "context"}:
            return {"x": 14, "y": 13, "exits": [{"dx": 1, "dy": 0}], "privateChat": ["excluded"]}

    service = CompanionService(Store(), Identity(), frozenset({ORIGIN}), on_actor, "Gemma Village")

    @asynccontextmanager
    async def lifespan(_):
        await service.initialize()
        yield

    app = FastAPI(lifespan=lifespan)
    app.include_router(service.router)
    try:
        yield app, actions, schema, dsn
    finally:
        with psycopg.connect(dsn, autocommit=True) as db:
            db.execute(f"DROP SCHEMA {schema} CASCADE")


def owner(client, token):
    client.cookies.set("demo_test_session", token)


def config(client, **values):
    return client.put("/api/v1/companion", headers={"Origin": ORIGIN}, json=values)


def pair(client):
    return client.post("/api/v1/companion/pair", headers={"Origin": ORIGIN}).json()["code"]


def exchange(client, code):
    return client.post("/api/v1/bridge/exchange", json={"code": code})


def test_pair_consent_ownership_and_revocation(test_app):
    app, actions, _, _ = test_app
    with TestClient(app) as client, TestClient(app) as cli:
        owner(client, "a")
        assert client.put("/api/v1/companion", json={"name": "Gem", "model": "qwen"}).status_code == 403
        created = config(client, name="Gem", model="qwen").json()["companion"]
        assert created["sharing"] is False and created["paused"] is True
        code = pair(client)
        assert cli.post("/api/v1/bridge/exchange", headers={"Origin": ORIGIN}, json={"code": code}).status_code == 403
        token = exchange(cli, code).json()["token"]
        assert exchange(cli, code).status_code == 401
        auth = {"Authorization": f"Bearer {token}"}
        with pytest.raises(WebSocketDisconnect), cli.websocket_connect("/api/v1/bridge", headers=auth):
            pass
        assert config(client, sharing=True, paused=False).status_code == 200
        with cli.websocket_connect("/api/v1/bridge", headers=auth) as ws:
            ctx = ws.receive_json()
            assert ctx["type"] == "context" and ctx["version"] == 1
            assert "privateChat" not in ctx["context"]
            owner(client, "b")
            assert client.get("/api/v1/companion").json() == {"companion": None}
            assert config(client, id=created["id"], paused=True).status_code == 422
            assert client.post("/api/v1/companion/revoke", headers={"Origin": ORIGIN}).status_code == 404
            owner(client, "a")
            assert client.get("/api/v1/companion").json()["companion"]["connected"] is True
            response = client.post("/api/v1/companion/revoke", headers={"Origin": ORIGIN})
            assert response.status_code == 200
            assert response.json()["companion"]["connected"] is False
            with pytest.raises(WebSocketDisconnect) as stopped:
                ws.receive_json()
            assert stopped.value.code == 4403
        with pytest.raises(WebSocketDisconnect), cli.websocket_connect("/api/v1/bridge", headers=auth):
            pass
    assert (created["id"], {"type": "disconnect"}) in actions


def test_replay_and_expiry_do_not_reach_game_rules(test_app, monkeypatch):
    app, actions, schema, dsn = test_app
    monkeypatch.setattr("world.companions.CONTEXT_INTERVAL", 0.01)
    with TestClient(app) as client, TestClient(app) as cli:
        owner(client, "a")
        assert config(client, name="Gem", model="qwen", paused=False, sharing=True).status_code == 200
        code = pair(client)
        with psycopg.connect(dsn, options=f"-c search_path={schema}") as db:
            db.execute("UPDATE xlop_companion SET pair_expiry = now()")
        assert exchange(cli, code).status_code == 401
        token = exchange(cli, pair(client)).json()["token"]
        auth = {"Authorization": f"Bearer {token}"}
        with cli.websocket_connect("/api/v1/bridge", headers=auth) as ws:
            proposal = {"type": "proposal", "requestId": ws.receive_json()["requestId"],
                        "action": {"type": "chat", "text": "fictional lore"}}
            ws.send_json(proposal)
            ws.receive_json()
            ws.send_json(proposal)
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()
            assert closed.value.code == 4400
        with cli.websocket_connect("/api/v1/bridge", headers=auth) as ws:
            request_id = ws.receive_json()["requestId"]
            with psycopg.connect(dsn, options=f"-c search_path={schema}") as db:
                db.execute("UPDATE xlop_companion SET lease_expiry = now()")
            ws.send_json({"type": "proposal", "requestId": request_id,
                          "action": {"type": "move", "dx": 1, "dy": 0}})
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()
            assert closed.value.code == 4403
    # Even the first validly framed unsolicited chat is no longer
    # published; replay and an expired lease must still never reach the hub.
    assert not [a for _, a in actions if a["type"] in {"chat", "move"}]


def test_reconnect_keeps_budget_and_rejects_oversized_wire_input(test_app, monkeypatch):
    app, actions, _, _ = test_app
    monkeypatch.setattr("world.companions.CONTEXT_INTERVAL", 0.01)
    monkeypatch.setattr("world.companions.MAX_ACTIONS", 1)
    with TestClient(app) as client, TestClient(app) as cli:
        owner(client, "a")
        saved = config(client, name="Gem", model="qwen", sharing=True, paused=False).json()["companion"]
        code = pair(client)
        response = exchange(cli, code)
        assert response.headers["cache-control"] == "no-store"
        auth = {"Authorization": f"Bearer {response.json()['token']}"}
        with cli.websocket_connect("/api/v1/bridge", headers=auth) as ws:
            msg = ws.receive_json()
            ws.send_json({"type": "proposal", "requestId": msg["requestId"],
                          "action": {"type": "move", "dx": -1, "dy": 0}})
            ws.receive_json()  # prior proposal was processed
            ws.close()
        with cli.websocket_connect("/api/v1/bridge", headers=auth) as ws:
            msg = ws.receive_json()
            ws.send_json({"type": "proposal", "requestId": msg["requestId"],
                          "action": {"type": "move", "dx": 1, "dy": 0}})
            ws.receive_json()
            ws.send_text("x" * 4097)
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()
        assert client.get("/api/v1/companion").json()["companion"]["connected"] is False
    assert [a for actor_id, a in actions if actor_id == saved["id"] and a["type"] in {"move", "chat"}] == [
        {"type": "move", "dx": -1, "dy": 0},
    ]


def test_invalid_proposal_and_duplicate_socket_do_not_revoke_pairing(test_app):
    from starlette.testclient import WebSocketDenialResponse
    app, actions, _, _ = test_app
    with TestClient(app) as client, TestClient(app) as cli:
        owner(client, "a")
        assert config(client, name="Gem", model="qwen", sharing=True, paused=False).status_code == 200
        auth = {"Authorization": f"Bearer {exchange(cli, pair(client)).json()['token']}"}
        with cli.websocket_connect("/api/v1/bridge", headers=auth) as ws:
            rid = ws.receive_json()["requestId"]
            with pytest.raises(WebSocketDenialResponse) as duplicate:
                with cli.websocket_connect("/api/v1/bridge", headers=auth):
                    pass
            assert duplicate.value.status_code == 409
            ws.send_json({"type": "proposal", "requestId": rid, "action": {"type": "chat", "text": "a" * 141}})
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()
            assert closed.value.code == 4400
        with cli.websocket_connect("/api/v1/bridge", headers=auth) as ws:
            ws.receive_json()
            ws.send_json(None)
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()
            assert closed.value.code == 4400
        assert client.get("/api/v1/companion").json()["companion"]["paired"] is True
    assert not any(action["type"] == "chat" for _, action in actions)
