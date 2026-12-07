"""Single-process authoritative Gemma Village demo."""
import asyncio
from collections import deque
from collections.abc import Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field, replace
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import time
from typing import Any
import unicodedata
import uuid

from anyio import CancelScope
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from psycopg import Error as DatabaseError

from .map_data import DEFAULT_WORLD_PATH, WorldMap, load_world
from .storage import Player, PostgresStore, Store

MAX_PEERS = 32
MAX_FRAME_BYTES = 4096
MAX_MESSAGE_RATE = 40
JOIN_TIMEOUT = 10.0
MOVE_INTERVAL = 0.125
CHAT_COUNT = 5
CHAT_WINDOW = 10.0
LOCAL_ORIGINS = "http://127.0.0.1:5173,http://localhost:5173"
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}", flags=re.ASCII)
LOG = logging.getLogger(__name__)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def read_unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def normalized_name(value: object) -> str | None:
    if not isinstance(value, str) or not all(
        c in " _-" or unicodedata.category(c)[0] in "LMN" for c in value
    ):
        return None
    name = unicodedata.normalize("NFC", value.strip())
    if not 2 <= len(name) <= 24 or not any(c.isalnum() for c in name):
        return None
    return name


def normalized_chat(value: object) -> str | None:
    if not isinstance(value, str) or any(unicodedata.category(c)[0] == "C" for c in value):
        return None
    clean = value.strip()
    return clean if len(value) <= 200 and clean else None


@dataclass(eq=False)
class Peer:
    player: Player | None = None
    messages: asyncio.Queue[dict[str, Any]] = field(default_factory=lambda: asyncio.Queue(32))
    overload: asyncio.Event = field(default_factory=asyncio.Event)
    attempted_moves_at: float = float("-inf")
    chats_at: deque[float] = field(default_factory=deque)
    frames_at: deque[float] = field(default_factory=deque)

    def send(self, message: dict[str, Any]) -> None:
        if self.overload.is_set():
            return
        try:
            self.messages.put_nowait(message)
        except asyncio.QueueFull:
            self.overload.set()

    def error(self, code: str, message: str) -> None:
        self.send({"type": "error", "code": code, "message": message})


def within_window(history: deque[float], now: float, limit: int, window: float) -> bool:
    while history and now - history[0] >= window:
        history.popleft()
    if len(history) >= limit:
        return False
    history.append(now)
    return True


class Hub:
    def __init__(self, world: WorldMap, store: Store, clock: Callable[[], float]) -> None:
        self.world, self.store, self.clock = world, store, clock
        self.lock = asyncio.Lock()
        self.connected: dict[str, Peer] = {}
        self.open_sockets = 0

    def snapshot(self) -> list[dict[str, Any]]:
        return [peer.player.public() for peer in self.connected.values() if peer.player is not None]

    def broadcast(self, message: dict[str, Any], *, except_peer: Peer | None = None) -> None:
        for peer in self.connected.values():
            if peer is not except_peer:
                peer.send(message)

    def broadcast_players(self, *, except_peer: Peer | None = None) -> None:
        self.broadcast({"type": "players", "players": self.snapshot()}, except_peer=except_peer)

    async def leave(self, peer: Peer) -> None:
        async with self.lock:
            player = peer.player
            if player is not None and self.connected.get(player.id) is peer:
                del self.connected[player.id]
                self.broadcast_players()

    async def dispatch(self, peer: Peer, data: dict[str, Any]) -> None:
        async with self.lock:
            kind = data.get("type")
            if peer.player is None:
                if kind != "join":
                    peer.error("join_required", "Join Gemma Village first.")
                else:
                    await self.join(peer, data)
            elif kind == "move":
                await self.move(peer, data)
            elif kind == "chat":
                self.chat(peer, data)
            else:
                peer.error("unknown_message", "Unsupported message type.")

    async def join(self, peer: Peer, data: dict[str, Any]) -> None:
        if data.keys() - {"type", "nickname", "resumeToken"}:
            peer.error("invalid_join", "Unsupported join fields.")
            return
        if "resumeToken" in data:
            token = data["resumeToken"]
            if not isinstance(token, str) or not TOKEN_PATTERN.fullmatch(token):
                peer.error("invalid_resume", "That saved guest session cannot be resumed.")
                return
            player = await self.store.load_player(self.world.id, token_digest(token))
            if player is None:
                peer.error("invalid_resume", "That saved guest session cannot be resumed.")
                return
            if player.id in self.connected:
                peer.error("session_active", "This guest is already connected.")
                return
            if not self.world.passable(player.x, player.y):
                player = replace(player, x=self.world.spawn[0], y=self.world.spawn[1])
                await self.store.move_player(self.world.id, player)
        else:
            nickname = normalized_name(data.get("nickname"))
            if nickname is None:
                peer.error("invalid_nickname", "Use 2–24 letters, numbers, spaces, hyphens or underscores.")
                return
            token = secrets.token_urlsafe(32)
            player = Player(str(uuid.uuid4()), nickname, *self.world.spawn)
            await self.store.create_player(self.world.id, token_digest(token), player)

        peer.player = player
        self.connected[player.id] = peer
        peer.send({
            "type": "welcome", "selfId": player.id, "resumeToken": token,
            "world": self.world.data, "players": self.snapshot(),
        })
        self.broadcast_players(except_peer=peer)

    async def move(self, peer: Peer, data: dict[str, Any]) -> None:
        dx, dy = data.get("dx"), data.get("dy")
        if (set(data) != {"type", "dx", "dy"} or type(dx) is not int
                or type(dy) is not int or abs(dx) + abs(dy) != 1):
            peer.error("invalid_move", "Move one tile in a cardinal direction.")
            return
        now = self.clock()
        if now - peer.attempted_moves_at < MOVE_INTERVAL:
            peer.error("move_rate", "You are moving too fast.")
            return
        peer.attempted_moves_at = now
        assert peer.player is not None
        new = replace(peer.player, x=peer.player.x + dx, y=peer.player.y + dy)
        if not self.world.passable(new.x, new.y):
            peer.error("blocked", "You cannot walk there.")
            return
        await self.store.move_player(self.world.id, new)
        peer.player = new
        self.broadcast_players()

    def chat(self, peer: Peer, data: dict[str, Any]) -> None:
        clean = normalized_chat(data.get("text")) if set(data) == {"type", "text"} else None
        if clean is None:
            peer.error("invalid_chat", "Use a single line of 1–200 characters.")
            return
        if not within_window(peer.chats_at, self.clock(), CHAT_COUNT, CHAT_WINDOW):
            peer.error("chat_rate", "Wait a few seconds before sending another message.")
            return
        assert peer.player is not None
        self.broadcast({
            "type": "chat", "playerId": peer.player.id,
            "nickname": peer.player.nickname, "text": clean,
        })


async def read_socket(ws: WebSocket, hub: Hub, peer: Peer) -> int | None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + JOIN_TIMEOUT
    while True:
        try:
            if peer.player is None:
                frame = await asyncio.wait_for(ws.receive(), timeout=max(0.0, deadline - loop.time()))
            else:
                frame = await ws.receive()
        except TimeoutError:
            return 1008
        if frame["type"] == "websocket.disconnect":
            return None
        if not within_window(peer.frames_at, hub.clock(), MAX_MESSAGE_RATE, 1.0):
            return 1008
        raw = frame.get("text")
        if not isinstance(raw, str):
            peer.error("invalid_message", "Send WebSocket text frames with a JSON object.")
            continue
        if len(raw.encode("utf-8")) > MAX_FRAME_BYTES:
            return 1009
        try:
            data = json.loads(raw, object_pairs_hook=read_unique_keys)
        except (ValueError, RecursionError):
            data = None
        if not isinstance(data, dict):
            peer.error("invalid_message", "Send a JSON object.")
            continue
        await hub.dispatch(peer, data)


async def write_socket(ws: WebSocket, peer: Peer) -> None:
    while True:
        await ws.send_json(await peer.messages.get())


def create_app(
    *,
    store: Store | None = None,
    map_path: Path | None = None,
    clock: Callable[[], float] = time.monotonic,
    allowed_origins: frozenset[str] | None = None,
) -> FastAPI:
    """Inject store/clock for tests; all normal operation requires PostgreSQL."""
    origins = allowed_origins if allowed_origins is not None else frozenset(
        item.strip() for item in os.getenv("ALLOWED_ORIGINS", LOCAL_ORIGINS).split(",")
        if item.strip()
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        world = load_world(map_path or Path(os.getenv("WORLD_PATH", DEFAULT_WORLD_PATH)))
        active_store = store
        if active_store is None:
            dsn = os.getenv("DATABASE_URL")
            if not dsn:
                raise RuntimeError("DATABASE_URL is required")
            active_store = PostgresStore(dsn)
        try:
            await active_store.initialize(world)
        except DatabaseError:
            raise RuntimeError("PostgreSQL initialization failed") from None
        app.state.hub = Hub(world, active_store, clock)
        yield

    app = FastAPI(title="XLOP WORLD", version="0.1.0", lifespan=lifespan)

    @app.get("/health")
    async def health():
        try:
            await app.state.hub.store.ready()
        except (DatabaseError, OSError, RuntimeError):
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return {"status": "ok"}

    @app.websocket("/ws")
    async def socket(ws: WebSocket) -> None:
        hub: Hub = app.state.hub
        if ws.headers.get("origin") not in origins or hub.open_sockets >= MAX_PEERS:
            await ws.close(code=1008)
            return
        hub.open_sockets += 1
        peer = Peer()
        tasks: set[asyncio.Task] = set()
        code: int | None = None
        try:
            await ws.accept()
            reader = asyncio.create_task(read_socket(ws, hub, peer))
            writer = asyncio.create_task(write_socket(ws, peer))
            overload = asyncio.create_task(peer.overload.wait())
            tasks.update((reader, writer, overload))
            finished, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            if reader in finished:
                code = reader.result()
            elif overload in finished:
                code = 1013
            else:
                writer.result()
        except (WebSocketDisconnect, OSError):
            pass
        except (DatabaseError, RuntimeError):
            LOG.warning("WebSocket session closed due to internal state/transport failure.")
            code = 1011
        finally:
            for task in tasks:
                task.cancel()
            # Test ASGI and real hosting may cancel the request on disconnect.
            # Remove presence even while the owning scope is unwinding.
            with CancelScope(shield=True):
                try:
                    await asyncio.gather(*tasks, return_exceptions=True)
                finally:
                    hub.open_sockets -= 1
                    await hub.leave(peer)
                if code is not None:
                    with suppress(WebSocketDisconnect, RuntimeError, OSError, TimeoutError):
                        await asyncio.wait_for(ws.close(code=code), timeout=1)

    return app


app = create_app()
