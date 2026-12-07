from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import uuid

from fastapi.testclient import TestClient
import psycopg
import pytest
from starlette.websockets import WebSocketDisconnect

from world.app import create_app
from world.map_data import DEFAULT_WORLD_PATH, load_world
from world.storage import Player, PostgresStore

ORIGIN = {"Origin": "http://127.0.0.1:5173"}
TEST_MAP = {
    "id": "test-gemma-village", "name": "Gemma Village", "tileSize": 32,
    "width": 7, "height": 6, "spawn": {"x": 1, "y": 2},
    "tiles": ["#######", "#~..T.#", "#===..#", "#.T...#", "#.....#", "#######"],
    "mayor": {"x": 3, "y": 2, "name": "Gemma", "dialogue": "The world dreams."},
    "sign": {"x": 4, "y": 2, "population": "1B", "text": "Population 1B"},
}


@dataclass
class MemoryStore:
    players: dict[tuple[str, str], Player] = field(default_factory=dict)
    available: bool = True

    async def initialize(self, world):
        self.world = world

    async def ready(self):
        if not self.available:
            raise OSError("Unreachable")

    async def load_player(self, world_id, token_hash):
        return self.players.get((world_id, token_hash))

    async def create_player(self, world_id, token_hash, player):
        self.players[world_id, token_hash] = player

    async def move_player(self, world_id, player):
        for key, old in self.players.items():
            if key[0] == world_id and old.id == player.id:
                self.players[key] = player
                return
        raise AssertionError("Unknown player")


class Clock:
    now = 0.0

    def __call__(self):
        return self.now

    def advance(self, seconds=0.2):
        self.now += seconds


@pytest.fixture
def memory_world(tmp_path):
    path = tmp_path / "world.json"
    path.write_text(json.dumps(TEST_MAP), encoding="utf-8")
    store = MemoryStore()
    clock = Clock()
    return create_app(store=store, map_path=path, clock=clock), store, clock, path


def join(ws, nickname, token=None):
    msg = {"type": "join", "nickname": nickname}
    if token is not None:
        msg["resumeToken"] = token
    ws.send_json(msg)
    welcome = ws.receive_json()
    assert welcome["type"] == "welcome", welcome
    return welcome


def move(ws, dx, dy):
    ws.send_json({"type": "move", "dx": dx, "dy": dy})
    return ws.receive_json()


def self_state(message, player_id):
    return next(p for p in message["players"] if p["id"] == player_id)


def test_repo_world_is_valid():
    world = load_world(DEFAULT_WORLD_PATH)
    assert world.data["name"] == "Gemma Village"
    assert world.passable(*world.spawn)
    assert {"#", "T", "~", "=", "."} <= set("".join(world.tiles))
    assert not world.passable(-1, world.spawn[1])
    assert not world.passable(world.width, world.spawn[1])


def test_live_presence_movement_chat_and_disconnect(memory_world):
    app, _, _, _ = memory_world
    with TestClient(app) as client:
        with client.websocket_connect("/ws", headers=ORIGIN) as left:
            a = join(left, "Honza")
            assert self_state(a, a["selfId"])["nickname"] == "Honza"
            with client.websocket_connect("/ws", headers=ORIGIN) as right:
                b = join(right, "Gemma Fan")
                expected = {a["selfId"], b["selfId"]}
                assert {p["id"] for p in left.receive_json()["players"]} == expected
                assert {p["id"] for p in b["players"]} == expected
                assert "resumeToken" not in repr(b["players"])
                change = move(left, 1, 0)
                assert self_state(change, a["selfId"]) == {
                    "id": a["selfId"], "nickname": "Honza", "x": 2, "y": 2,
                }
                assert right.receive_json() == change
                text = "<b>Čau!</b>"
                left.send_json({"type": "chat", "text": text})
                message = left.receive_json()
                assert message == {
                    "type": "chat", "playerId": a["selfId"], "nickname": "Honza", "text": text,
                }
                assert right.receive_json() == message
            assert left.receive_json()["players"] == [self_state(change, a["selfId"])]


@pytest.mark.parametrize("dx,dy", [(1, 1), (2, 0), (False, 1), (1.0, 0), (0, 0), ("1", 0)])
def test_invalid_moves_are_rejected(memory_world, dx, dy):
    app, _, _, _ = memory_world
    with TestClient(app) as client, client.websocket_connect("/ws", headers=ORIGIN) as ws:
        join(ws, "Honza")
        assert move(ws, dx, dy)["code"] == "invalid_move"


def test_walls_water_trees_and_movement_rate(memory_world):
    app, _, clock, _ = memory_world
    with TestClient(app) as client, client.websocket_connect("/ws", headers=ORIGIN) as ws:
        result = join(ws, "Honza")
        assert move(ws, -1, 0)["code"] == "blocked"  # wall
        assert move(ws, 1, 0)["code"] == "move_rate"
        clock.advance()
        assert move(ws, 0, -1)["code"] == "blocked"  # water
        clock.advance()
        assert self_state(move(ws, 1, 0), result["selfId"])["x"] == 2
        clock.advance()
        assert move(ws, 0, 1)["code"] == "blocked"  # tree


def test_rejects_bad_json_spoofing_and_chat_rate(memory_world):
    app, _, clock, _ = memory_world
    with TestClient(app) as client, client.websocket_connect("/ws", headers=ORIGIN) as ws:
        ws.send_bytes(b"{}")
        assert ws.receive_json()["code"] == "invalid_message"
        ws.send_text('{"type":"join","nickname":"One","nickname":"Two"}')
        assert ws.receive_json()["code"] == "invalid_message"
        ws.send_json({"type": "chat", "text": "Not yet"})
        assert ws.receive_json()["code"] == "join_required"
        ws.send_json({"type": "join", "nickname": "<img>"})
        assert ws.receive_json()["code"] == "invalid_nickname"
        join(ws, "Černý kůň")
        for text in ["", "x" * 201, "nul\u0000", "a\nb", "x\u202e", 27]:
            ws.send_json({"type": "chat", "text": text})
            assert ws.receive_json()["code"] == "invalid_chat"
        ws.send_json({"type": "chat", "nickname": "Fake", "text": "Spoofed"})
        assert ws.receive_json()["code"] == "invalid_chat"
        for _ in range(5):
            ws.send_json({"type": "chat", "text": "Allowed."})
            assert ws.receive_json()["type"] == "chat"
        ws.send_json({"type": "chat", "text": "Too fast."})
        assert ws.receive_json()["code"] == "chat_rate"
        clock.advance(10.0)
        ws.send_json({"type": "chat", "text": "Allowed again."})
        assert ws.receive_json()["type"] == "chat"


def test_active_token_cannot_join_twice_and_bad_token_can_retry(memory_world):
    app, _, _, _ = memory_world
    with TestClient(app) as client:
        with client.websocket_connect("/ws", headers=ORIGIN) as first:
            prior = join(first, "Host")
            with client.websocket_connect("/ws", headers=ORIGIN) as second:
                second.send_json({"type": "join", "nickname": "New", "resumeToken": prior["resumeToken"]})
                assert second.receive_json()["code"] == "session_active"
                second.send_json({"type": "join", "nickname": "New", "resumeToken": "a" * 43})
                assert second.receive_json()["code"] == "invalid_resume"
                assert join(second, "New")["selfId"] != prior["selfId"]
                assert first.receive_json()["type"] == "players"
            assert len(first.receive_json()["players"]) == 1


def test_oversize_closes_socket(memory_world):
    app, _, _, _ = memory_world
    with TestClient(app) as client, client.websocket_connect("/ws", headers=ORIGIN) as ws:
        ws.send_text("x" * 4097)
        with pytest.raises(WebSocketDisconnect) as err:
            ws.receive_json()
        assert err.value.code == 1009


def test_origin_and_retriable_health(memory_world):
    app, store, _, _ = memory_world
    with TestClient(app) as client:
        for headers in ({}, {"Origin": "http://example.test"}):
            with pytest.raises(WebSocketDisconnect), client.websocket_connect("/ws", headers=headers):
                pass
        assert client.get("/health").json() == {"status": "ok"}
        store.available = False
        health = client.get("/health")
        assert (health.status_code, health.json()) == (503, {"status": "unavailable"})


def exercise_restart(store, path: Path):
    with TestClient(create_app(store=store, map_path=path)) as client:
        with client.websocket_connect("/ws", headers=ORIGIN) as left:
            previous = join(left, "Stálý host")
            player_id = previous["selfId"]
            expected = self_state(move(left, 1, 0), player_id)
        with client.websocket_connect("/ws", headers=ORIGIN) as left:
            resumed = join(left, "Ignored nickname", previous["resumeToken"])
            assert resumed["selfId"] == player_id
            assert self_state(resumed, player_id) == expected
            left.send_json({"type": "chat", "text": "Ephemeral"})
            assert left.receive_json()["type"] == "chat"

    with TestClient(create_app(store=store, map_path=path)) as restarted:
        with restarted.websocket_connect("/ws", headers=ORIGIN) as left:
            resumed = join(left, "Changed", previous["resumeToken"])
            assert resumed["selfId"] == player_id
            assert resumed["players"] == [expected]
            assert resumed["world"]["name"] == "Gemma Village"
            assert "chat" not in resumed
    return previous, expected


def test_restart_path_with_test_store(memory_world):
    _, store, _, path = memory_world
    exercise_restart(store, path)


def test_postgres_restart_and_storage(tmp_path):
    dsn = os.getenv("XLOP_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set XLOP_TEST_DATABASE_URL to run with a disposable PostgreSQL.")
    world_id = f"test-gemma-{uuid.uuid4()}"
    path = tmp_path / "world.json"
    path.write_text(json.dumps({**TEST_MAP, "id": world_id}), encoding="utf-8")
    try:
        prior, expected = exercise_restart(PostgresStore(dsn), path)
        with psycopg.connect(dsn) as conn:
            row = conn.execute(
                "SELECT nickname, x, y, token_hash FROM xlop_guest WHERE id = %s",
                (prior["selfId"],),
            ).fetchone()
            assert row[:3] == (expected["nickname"], expected["x"], expected["y"])
            assert len(row[3]) == 64 and prior["resumeToken"] not in row[3]
            metadata = conn.execute("SELECT definition FROM xlop_world WHERE id = %s", (world_id,)).fetchone()
            assert metadata[0]["name"] == "Gemma Village"
    finally:
        with psycopg.connect(dsn) as conn:
            if conn.execute("SELECT to_regclass('xlop_guest')").fetchone()[0]:
                conn.execute("DELETE FROM xlop_guest WHERE world_id = %s", (world_id,))
            if conn.execute("SELECT to_regclass('xlop_instance_identity')").fetchone()[0]:
                conn.execute("DELETE FROM xlop_instance_identity WHERE map_id = %s", (world_id,))
            if conn.execute("SELECT to_regclass('xlop_world')").fetchone()[0]:
                conn.execute("DELETE FROM xlop_world WHERE id = %s", (world_id,))
