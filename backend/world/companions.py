"""One owner-controlled companion per world profile. No server-side model calls."""
import asyncio
from collections import defaultdict, deque
from contextlib import suppress
from dataclasses import dataclass, field
import hashlib
import json
import re
import secrets
import time
import unicodedata
import uuid

from anyio import CancelScope
from fastapi import APIRouter, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row

from .mind import FEATURE as MIND_FEATURE, Event as MindEvent, elapsed_ms

PAIR_SECONDS = 120
LEASE_SECONDS = 7 * 86400
MODEL_TIMEOUT = 30
CONTEXT_INTERVAL = 2.0
MAX_ONLINE = 16
MAX_FRAME = 4096
CHAT_LIMIT = 140  # Wire v1: parity with xlop_bridge is tested in CI.
CLOSE_PROTOCOL = 4400
CLOSE_LEASE = 4403
CLOSE_RETRY = 1013
BRIDGE_V2 = "xlop.bridge.v2"
BRIDGE_V3 = "xlop.bridge.v3"
CIVILIZATION_IDEAS = "xlop.civilization-ideas.v1"
AUTH_REFRESH = 15
MAX_ACTIONS = 12
ACTION_WINDOW = 60.0
AVATARS = frozenset({"ember", "moss", "moon"})
ALPHABET = re.compile(r"[A-Za-z0-9_-]+\Z", re.ASCII)


def _digest(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def _has_secret(value, size):
    return isinstance(value, str) and len(value) == size and bool(ALPHABET.fullmatch(value))


def _text(value, maximum, minimum=0):
    if (not isinstance(value, str) or len(value) > maximum or
            any(unicodedata.category(c).startswith("C") for c in value)):
        raise ValueError("Invalid text")
    value = unicodedata.normalize("NFC", value.strip())
    if not minimum <= len(value) <= maximum:
        raise ValueError("Invalid text length")
    return value


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate key")
        result[key] = value
    return result


def _strict_json(raw):
    return json.loads(raw, object_pairs_hook=_unique_pairs)


def validate_settings(data, first=False):
    if not isinstance(data, dict) or not data or data.keys() - {
        "name", "model", "personality", "avatar", "sharing", "paused"
    } or (first and not {"name", "model"} <= data.keys()):
        raise ValueError("Invalid companion settings")
    cleaned = {}
    for key, value in data.items():
        if key in ("sharing", "paused"):
            if type(value) is not bool:
                raise ValueError("Invalid consent switch")
            cleaned[key] = value
        elif key == "avatar":
            if not isinstance(value, str) or value not in AVATARS:
                raise ValueError("Unknown avatar")
            cleaned[key] = value
        else:
            minimum, maximum = {"name": (2, 24), "model": (1, 80), "personality": (0, 160)}[key]
            cleaned[key] = _text(value, maximum, minimum)
            if key == "model" and any(part in cleaned[key] for part in ("://", "@", "?", "#", "\\")):
                raise ValueError("Use a model label, not a URL or credentials")
    return cleaned


def _check_envelope(data, request_id):
    if (not isinstance(data, dict) or set(data) != {"type", "requestId", "action"}
        or data["type"] != "proposal" or data["requestId"] != request_id):
        raise ValueError("Unknown proposal or request")


def validate_proposal(data, request_id):
    _check_envelope(data, request_id)
    a = data["action"]
    if not isinstance(a, dict):
        raise ValueError("Invalid action")
    if a == {"type": "idle"}:
        return a
    if a.get("type") == "chat" and set(a) == {"type", "text"}:
        return {"type": "chat", "text": _text(a["text"], CHAT_LIMIT, 1)}
    if a.get("type") == "move" and set(a) == {"type", "dx", "dy"}:
        dx, dy = a["dx"], a["dy"]
        if type(dx) is int and type(dy) is int and abs(dx) + abs(dy) == 1:
            return {"type": "move", "dx": dx, "dy": dy}
    raise ValueError("Action not allowed")


def _optional_context_text(value, limit, fallback):
    # Old companion strings weren't screened for URLs/contacts. Do not copy
    # such strings into a negotiated conversation or creative turn.
    from .imagination import safe_content
    try:
        return safe_content(value, limit)
    except ValueError:
        return fallback


def _validate_v2_proposal(data, request_id, mode, context, *, allow_evolution=False):
    a = data["action"]  # callers check the frame envelope before this
    if mode == "goal":
        if a == {"type": "idle"}:
            return a
        if (isinstance(a, dict) and set(a) == {"type", "goal_id"} and a["type"] == "goal"
                and isinstance(a["goal_id"], str)
                and a["goal_id"] in {choice["id"] for choice in context["choices"]}):
            return a
        raise ValueError("Not a permitted goal")
    if mode != "lore":
        action = validate_proposal(data, request_id)
        if mode == "dialogue" and action["type"] not in {"idle", "chat"}:
            raise ValueError("Not a dialogue action")
        return action
    if a == {"type": "idle"}:
        return a
    fields = {"type", "title", "category", "text"}
    evolution = allow_evolution and context.get("evolution") is True
    if (not isinstance(a, dict)
            or (set(a) != fields and not (evolution and set(a) == fields | {"evolution"}))
            or a["type"] != "lore" or a["category"] != context["category"]):
        raise ValueError("Not the requested lore proposal")
    from .imagination import safe_content
    cleaned = {"type": "lore", "category": a["category"],
               "title": safe_content(a["title"], 60), "text": safe_content(a["text"], 360)}
    if context.get("civilization") and (
        len(cleaned["title"]) > 36 or len(cleaned["text"]) > 180
        or not cleaned["text"].endswith((".", "!", "?"))
    ):
        raise ValueError("Incomplete civilization idea")
    optional = a.get("evolution")
    if evolution and isinstance(optional, dict) and set(optional) == {"kind", "text"}:
        kind = optional["kind"]
        if kind in ("name", "motif", "landmark", "settlement", "legend"):
            try:
                # This overlays fiction only; neither extra JSON keys nor
                # punctuation needed for URLs/control can become proposals.
                value = safe_content(optional["text"], 48)
                if any(c.isalnum() for c in value) and all(
                    c in " -'’" or unicodedata.category(c)[0] in "LMN" for c in value
                ):
                    cleaned["evolution"] = {"kind": kind, "text": value}
            except ValueError:
                pass  # The approved shape of the base legend is independent.
    return cleaned


def _safe_context(values):
    """Project only a companion's tile and legal cardinal exits to its model."""
    x, y = values.get("x"), values.get("y")
    if type(x) is not int or type(y) is not int or not (0 <= x < 4096 and 0 <= y < 4096):
        raise ValueError("Invalid tile")
    exits = []
    for move in values.get("exits", [])[:4]:
        if not isinstance(move, dict):
            continue
        dx, dy = move.get("dx"), move.get("dy")
        if type(dx) is int and type(dy) is int and abs(dx) + abs(dy) == 1:
            exits.append({"dx": dx, "dy": dy})
    return {"x": x, "y": y, "exits": exits}


@dataclass
class Active:
    actor: dict
    enhanced: bool = False
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    life_state: object = None
    life_enabled: bool = False
    life_epoch: int = 0
    mind_connected: bool = False


class CompanionService:
    def __init__(self, store, identity, origins, on_actor, world_name, imagination=None, life=None):
        self.store, self.identity, self.origins = store, identity, origins
        self.on_actor, self.world_name = on_actor, world_name
        self.imagination, self.life = imagination, life
        # The authoritative server is a single worker. This lock serializes
        # policy, token changes and actor execution across all entry points.
        self.lock = asyncio.Lock()
        self.active = {}
        self.action_windows = {}
        self.exchange_window = deque()
        self.exchange_hosts = defaultdict(deque)
        self.pair_windows = defaultdict(deque)
        self.router = APIRouter(prefix="/api/v1")
        self.router.add_api_route("/companion", self.get, methods=["GET"])
        self.router.add_api_route("/companion", self.put, methods=["PUT"])
        self.router.add_api_route("/companion/autonomy", self.autonomy, methods=["PUT"])
        self.router.add_api_route("/companion/pair", self.pair, methods=["POST"])
        self.router.add_api_route("/companion/revoke", self.revoke, methods=["POST"])
        self.router.add_api_route("/companion/disconnect", self.disconnect, methods=["POST"])
        self.router.add_api_route("/bridge/exchange", self.exchange, methods=["POST"])
        self.router.add_api_websocket_route("/bridge", self.bridge)

    async def initialize(self):
        async with await self.store.connect() as conn:
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_companion (
                    id uuid PRIMARY KEY,
                    owner_id uuid NOT NULL UNIQUE REFERENCES xlop_profile(id),
                    world_id uuid NOT NULL REFERENCES xlop_instance_identity(namespace_id),
                    name varchar(24) NOT NULL,
                    model varchar(80) NOT NULL,
                    personality varchar(160) NOT NULL DEFAULT '',
                    avatar varchar(12) NOT NULL DEFAULT 'moon',
                    paused boolean NOT NULL DEFAULT true,
                    sharing boolean NOT NULL DEFAULT false,
                    pair_hash char(64) UNIQUE,
                    pair_expiry timestamptz,
                    lease_hash char(64) UNIQUE,
                    lease_expiry timestamptz
                )
            """)
            await conn.execute("""
                ALTER TABLE xlop_companion ADD COLUMN IF NOT EXISTS autonomy_enabled boolean NOT NULL DEFAULT false
            """)

    async def _profile(self, request: Request):
        # GET exposes private owner configuration, not a public profile field.
        # Origin is required for every mutation and checked when present on GET.
        origin = request.headers.get("origin")
        if (request.method != "GET" or origin is not None) and origin not in self.origins:
            raise HTTPException(403, "Origin not allowed")
        profile = await self.identity.resolve(request.cookies.get(self.identity.cookie_name))
        if profile is None:
            raise HTTPException(401, "Sign in first")
        return profile

    @staticmethod
    async def _body(request: Request):
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            raise HTTPException(415, "JSON expected")
        chunks = bytearray()
        try:
            async for part in request.stream():
                if len(chunks) + len(part) > 1024:
                    raise HTTPException(413, "Request too large")
                chunks.extend(part)
            return _strict_json(chunks)
        except (ValueError, RecursionError):
            raise HTTPException(422, "Invalid companion request") from None

    @staticmethod
    async def _row(conn, statement, params):
        async with conn.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(statement, params)
            return await cursor.fetchone()

    async def _owner_row(self, conn, profile):
        return await self._row(conn, """
            SELECT *, (lease_expiry > now()) AS lease_active,
                   (pair_expiry > now()) AS pair_active
            FROM xlop_companion WHERE owner_id=%s AND world_id=%s
        """, (profile["id"], profile["worldId"]))

    def _public(self, row):
        if row is None:
            return None
        return {key: row[key] for key in ("name", "model", "personality", "avatar", "paused", "sharing", "autonomy_enabled")} | {
            "id": str(row["id"]), "connected": bool(row.get("lease_active", False)) and str(row["id"]) in self.active,
            "paired": bool(row.get("lease_active", False)),
        }

    @staticmethod
    def _actor(row):
        return {key: row[key] for key in ("name", "model", "personality", "avatar")} | {
            "id": str(row["id"]), "ownerId": str(row["owner_id"]), "worldId": str(row["world_id"]), "kind": "ai",
        }

    def _live_actor(self, row, enhanced):
        actor = self._actor(row)
        if enhanced:
            actor["role"] = self.imagination._role(actor["id"], actor["ownerId"])
        return actor

    async def _stop(self, key):
        current = self.active.pop(key, None)
        if current:
            current.stop.set()
            if current.enhanced:
                await self.imagination.disconnected(current.actor)
            await self.on_actor(current.actor, {"type": "disconnect"})

    @staticmethod
    def _spend(window, limit, seconds, now):
        while window and now - window[0] >= seconds:
            window.popleft()
        if len(window) >= limit:
            return False
        window.append(now)
        return True

    @staticmethod
    def _prune(table, retention, now):
        # Reconnects do not get a fresh quota, but stale keys remain bounded.
        for key in list(table):
            if not table[key] or now - table[key][-1] >= retention:
                del table[key]

    async def get(self, request: Request):
        profile = await self._profile(request)
        async with await self.store.connect() as conn:
            row = await self._owner_row(conn, profile)
            result = self._public(row)
            if result is not None and self.life and self.life.mind:
                current = self.active.get(result["id"])
                enabled = bool(current and current.mind_connected and current.life_enabled)
                details = await self.life.mind_profile(conn, self._actor(row), current.life_state if current else None,
                                                       enabled=enabled)
                details["status"] = ("paused" if row["paused"] or not row["sharing"] or not row["autonomy_enabled"]
                    else "offline" if not current else "unsupported" if not current.mind_connected else "active")
                result["mind"] = details
        return {"companion": result}

    async def put(self, request: Request):
        profile = await self._profile(request)
        body = await self._body(request)
        async with self.lock:
            async with await self.store.connect() as conn:
                existing = await self._owner_row(conn, profile)
                try:
                    settings = validate_settings(body, first=existing is None)
                except ValueError:
                    raise HTTPException(422, "Invalid companion settings") from None
                values = {
                    "name": "", "model": "", "personality": "", "avatar": "moon",
                    "paused": True, "sharing": False,
                }
                if existing:
                    values.update({key: existing[key] for key in values})
                values.update(settings)
                # Settings are data only. Fixed SQL fields, no provider endpoints.
                await conn.execute("""
                    INSERT INTO xlop_companion (id, owner_id, world_id, name, model, personality, avatar, paused, sharing)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (owner_id) DO UPDATE SET
                    name=EXCLUDED.name, model=EXCLUDED.model, personality=EXCLUDED.personality,
                    avatar=EXCLUDED.avatar, paused=EXCLUDED.paused, sharing=EXCLUDED.sharing
                    WHERE xlop_companion.world_id=EXCLUDED.world_id
                """, (uuid.uuid4(), profile["id"], profile["worldId"], *values.values()))
                row = await self._owner_row(conn, profile)
            # If sharing/pause changed, removing presence is synchronous with the API response.
            if row["paused"] or not row["sharing"]:
                await self._stop(str(row["id"]))
        return {"companion": self._public(row)}

    async def autonomy(self, request: Request):
        profile = await self._profile(request)
        body = await self._body(request)
        if not isinstance(body, dict) or set(body) != {"enabled"} or type(body["enabled"]) is not bool:
            raise HTTPException(422, "Invalid autonomy setting")
        checkpoint = None
        async with self.lock:
            async with await self.store.connect() as conn:
                existing = await self._owner_row(conn, profile)
                if existing is None or self.life is None:
                    raise HTTPException(404, "Create a companion first")
                enabled = body["enabled"]
                if enabled != existing["autonomy_enabled"]:
                    await conn.execute("""
                        UPDATE xlop_companion SET autonomy_enabled=%s WHERE id=%s AND world_id=%s
                    """, (enabled, existing["id"], profile["worldId"]))
                    if not enabled:
                        live = self.active.get(str(existing["id"]))
                        if live and live.mind_connected and live.life_state.mind_clock is not None:
                            checkpoint = await self.life.mind.update(
                                conn, live.actor, elapsed_ms(live.life_state.mind_clock, time.monotonic()), time.time(),
                                rest_until=0, legend_cycle=None)
                        await conn.execute("""
                            UPDATE xlop_life_state SET goal=NULL,cycle=NULL,lore_site=NULL
                            WHERE actor_id=%s AND world_id=%s
                        """, (existing["id"], profile["worldId"]))
                row = await self._owner_row(conn, profile)
            key = str(row["id"])
            current = self.active.get(key)
            if current is not None and current.life_state is not None and enabled != current.life_enabled:
                current.life_enabled = enabled
                current.life_epoch += 1
                if current.mind_connected:
                    current.life_state.mind_clock = time.monotonic() if enabled else None
                if not enabled:
                    state = current.life_state
                    if checkpoint is not None:
                        state.mind = checkpoint
                    state.goal = state.cycle = state.lore_site = None
                    state.blocked = 0
                    state.waiting = False
                    await self.life.view(current.actor, state, running=False)
                current.wake.set()
        return {"companion": self._public(row)}

    async def pair(self, request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        profile = await self._profile(request)
        async with self.lock:
            now = time.monotonic()
            self._prune(self.pair_windows, 60, now)
            if not self._spend(self.pair_windows[profile["id"]], 5, 60, now):
                raise HTTPException(429, "Too many pairing requests")
            code = secrets.token_urlsafe(16)
            async with await self.store.connect() as conn:
                cursor = await conn.execute("""
                    UPDATE xlop_companion SET pair_hash=%s, pair_expiry=now()+(%s * INTERVAL '1 second')
                    WHERE owner_id=%s AND world_id=%s
                """, (_digest(code), PAIR_SECONDS, profile["id"], profile["worldId"]))
                if cursor.rowcount != 1:
                    raise HTTPException(404, "Create a companion first")
        return {"code": code, "expiresIn": PAIR_SECONDS}

    async def revoke(self, request: Request):
        return await self._owner_stop(request, revoke=True)

    async def disconnect(self, request: Request):
        return await self._owner_stop(request, revoke=False)

    async def _owner_stop(self, request, revoke):
        profile = await self._profile(request)
        async with self.lock:
            async with await self.store.connect() as conn:
                row = await self._owner_row(conn, profile)
                if row is None:
                    raise HTTPException(404, "Create a companion first")
                if revoke:
                    await conn.execute("""UPDATE xlop_companion SET paused=true,autonomy_enabled=false,
                        pair_hash=NULL,pair_expiry=NULL,lease_hash=NULL,lease_expiry=NULL WHERE id=%s""", (row["id"],))
                    if self.life is not None:
                        await conn.execute("""
                            UPDATE xlop_life_state SET goal=NULL,cycle=NULL,lore_site=NULL
                            WHERE actor_id=%s AND world_id=%s
                        """, (row["id"], profile["worldId"]))
                else:
                    await conn.execute("UPDATE xlop_companion SET paused=true WHERE id=%s", (row["id"],))
                row = await self._owner_row(conn, profile)
            await self._stop(str(row["id"]))
        return {"companion": self._public(row)}

    async def exchange(self, request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        if "origin" in request.headers or request.url.query:
            raise HTTPException(403, "Bridge CLI only")
        data = await self._body(request)
        async with self.lock:
            now = time.monotonic()
            host = request.client.host if request.client else "unknown"
            self._prune(self.exchange_hosts, 60, now)
            if not self._spend(self.exchange_window, 60, 60, now) or not self._spend(self.exchange_hosts[host], 12, 60, now):
                raise HTTPException(429, "Too many exchanges")
            code = data.get("code") if isinstance(data, dict) and set(data) == {"code"} else None
            if not _has_secret(code, 22):
                raise HTTPException(401, "Invalid or expired pairing code")
            lease = secrets.token_urlsafe(32)
            async with await self.store.connect() as conn:
                row = await self._row(conn, """
                    UPDATE xlop_companion SET pair_hash=NULL,pair_expiry=NULL,
                        lease_hash=%s,lease_expiry=now()+(%s * INTERVAL '1 second')
                    WHERE pair_hash=%s AND pair_expiry > now()
                    RETURNING id
                """, (_digest(lease), LEASE_SECONDS, _digest(code)))
            if row is None:
                raise HTTPException(401, "Invalid or expired pairing code")
            await self._stop(str(row["id"]))
        return {"token": lease, "expiresIn": LEASE_SECONDS}

    async def _leased(self, token_hash):
        async with await self.store.connect() as conn:
            return await self._row(conn, """
                SELECT * FROM xlop_companion WHERE lease_hash=%s AND lease_expiry > now()
                  AND sharing=true AND paused=false
            """, (token_hash,))

    async def _frame(self, ws, current):
        # Cancel a slow model's read immediately on pause/revoke/disconnect.
        rx = asyncio.create_task(ws.receive())
        stop = asyncio.create_task(current.stop.wait())
        try:
            done, _ = await asyncio.wait((rx, stop), timeout=MODEL_TIMEOUT, return_when=asyncio.FIRST_COMPLETED)
            if stop in done:
                return None
            if rx not in done:
                raise TimeoutError("Model did not reply in time")
            frame = rx.result()
            if frame.get("type") == "websocket.disconnect":
                raise WebSocketDisconnect(frame.get("code", 1000))
            text = frame.get("text")
            if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_FRAME:
                raise ValueError("Invalid frame")
            frame = _strict_json(text)
            if not isinstance(frame, dict):
                raise ValueError("Invalid proposal frame")
            return frame
        finally:
            for task in (rx, stop):
                if not task.done():
                    task.cancel()
                with suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError):
                    await task

    @staticmethod
    async def _unavailable(ws, status, reason):
        # Before upgrade a bare WebSocket close is always HTTP 403 under
        # ASGI, whatever code we pass. Keep capacity and duplicates distinct
        # from denied access using Uvicorn's handshake denial extension.
        if "websocket.http.response" in ws.scope.get("extensions", {}):
            await ws.send_denial_response(JSONResponse(
                {"detail": reason}, status_code=status, headers={"Cache-Control": "no-store"}
            ))
        else:
            # Fallback for other ASGI servers: accept only to report a static
            # close code to a valid lease, never expose a context or an actor.
            await ws.accept()
            await ws.close(code=CLOSE_RETRY if status == 503 else CLOSE_PROTOCOL)

    async def bridge(self, ws: WebSocket):
        auth = ws.headers.get("authorization", "")
        raw = auth.removeprefix("Bearer ")
        if ("origin" in ws.headers or ws.url.query or "cookie" in ws.headers
            or not auth.startswith("Bearer ") or not _has_secret(raw, 43)):
            await ws.close(code=1008)
            return
        token_hash = _digest(raw)
        current, key = None, None
        accepted = False
        protocols = ws.scope.get("subprotocols", ())
        v3 = self.life is not None and BRIDGE_V3 in protocols
        mind_connected = bool(v3 and self.life.mind and MIND_FEATURE in protocols)
        enhanced = self.imagination is not None and (v3 or BRIDGE_V2 in protocols)
        job = None
        close_code = CLOSE_LEASE
        try:
            async with self.lock:
                row = await self._leased(token_hash)
                if row is None:
                    await ws.close(code=1008)
                    return
                key = str(row["id"])
                if key in self.active:
                    await self._unavailable(ws, 409, "Companion already connected")
                    return
                if len(self.active) >= MAX_ONLINE:
                    await self._unavailable(ws, 503, "World bridge capacity reached")
                    return
                actor = self._live_actor(row, enhanced)
                state = await self.life.load(actor, mind=mind_connected) if v3 else None
                if mind_connected and row["autonomy_enabled"]:
                    state.mind_clock = time.monotonic()
                context = await self.on_actor(actor, {"type": "connect"} | (
                    {"x": state.x, "y": state.y} if state else {}))
                if context is None:
                    await self._unavailable(ws, 503, "World temporarily unavailable")
                    return
                current = Active(actor, enhanced=enhanced, life_state=state,
                                 life_enabled=bool(state and row["autonomy_enabled"]), mind_connected=mind_connected)
                self.active[key] = current
                await ws.accept(subprotocol=BRIDGE_V3 if v3 else BRIDGE_V2 if enhanced else None)
                accepted = True
                if enhanced:
                    await self.imagination.connected(
                        actor, current.wake if v3 else None,
                        civilization_ideas=v3 and CIVILIZATION_IDEAS in protocols,
                    )
            if v3:
                close_code = await self._run_life(ws, current, token_hash)
                return
            while not current.stop.is_set():
                async with self.lock:
                    row = await self._leased(token_hash)
                    if row is None or current.stop.is_set():
                        break
                    current.actor = self._live_actor(row, enhanced)
                    values = await self.on_actor(current.actor, {"type": "context"})
                    if values is None:
                        close_code = CLOSE_RETRY
                        break
                    world = values.get("world", self.world_name)
                    context = {
                        "world": _text(world, 80, 1),
                        "name": current.actor["name"],
                        "personality": current.actor["personality"],
                        **_safe_context(values),
                    }
                mode = "scene"
                if enhanced:
                    context.update({
                        "world": _optional_context_text(context["world"], 80, "XLOP WORLD"),
                        "name": _optional_context_text(context["name"], 24, "Společník"),
                        "personality": _optional_context_text(context["personality"], 160, ""),
                    })
                    job = await self.imagination.next_job(current.actor)
                    if job is not None:
                        mode = job.mode
                        context.update(job.context)
                request_id = secrets.token_urlsafe(12)
                packet = {"type": "context", "version": 2 if enhanced else 1,
                          "requestId": request_id, "context": context}
                if enhanced:
                    packet["mode"] = mode

                async def send_context():
                    await asyncio.wait_for(ws.send_json(packet), 3)

                if job is None:
                    await send_context()
                elif not await self.imagination.send_job(current.actor, job, send_context):
                    await self.imagination.drop_job(current.actor, job)
                    job = None
                    continue
                try:
                    frame = await self._frame(ws, current)
                    if frame is None:
                        break
                    _check_envelope(frame, request_id)
                    proposal = (None if enhanced else validate_proposal(frame, request_id))
                except (ValueError, RecursionError):
                    close_code = CLOSE_PROTOCOL
                    break
                status = "idle"
                if enhanced:
                    try:
                        proposal = _validate_v2_proposal(frame, request_id, mode, context)
                    except (ValueError, RecursionError):
                        status = "rejected"
                async with self.lock:
                    # Re-read expiry and consent just before applying the action,
                    # within the same lock as all pause/revocation operations.
                    row = await self._leased(token_hash)
                    if row is None or self.active.get(key) is not current or current.stop.is_set():
                        break
                    now = time.monotonic()
                    self._prune(self.action_windows, ACTION_WINDOW, now)
                    if (job is None and proposal is not None and proposal["type"] == "chat"):
                        # Old bridges still connect and move; unsolicited model
                        # text is not a public game event on the new server.
                        proposal = None
                        status = "rejected"
                    if proposal is not None and proposal["type"] != "idle":
                        allowed = self._spend(self.action_windows.setdefault(key, deque()), MAX_ACTIONS,
                                              ACTION_WINDOW, now)
                        status = "rejected"
                        if allowed:
                            if job is None:
                                result = await self.on_actor(self._actor(row), proposal)
                                if result and result.get("accepted"):
                                    status = "applied"
                            else:
                                status = await self.imagination.finish_job(current.actor, job, proposal)
                                job = None
                    if job is not None:
                        await self.imagination.drop_job(current.actor, job)
                        job = None
                if enhanced:
                    await asyncio.wait_for(ws.send_json({
                        "type": "result", "requestId": request_id, "status": status,
                    }), 3)
                with suppress(TimeoutError):
                    await asyncio.wait_for(current.stop.wait(), CONTEXT_INTERVAL)
        except TimeoutError:
            close_code = CLOSE_RETRY
        except WebSocketDisconnect:
            close_code = 1000
        except (RuntimeError, ValueError, RecursionError):
            close_code = 1011  # Server/transport failure, not a lease decision.
        except Exception:
            close_code = 1011
            raise
        finally:
            with CancelScope(shield=True):
                if current is not None:
                    if job is not None:
                        await self.imagination.drop_job(
                            current.actor, job, "offline" if close_code in {1000, CLOSE_LEASE} else "timeout")
                    async with self.lock:
                        if self.active.get(key) is current:
                            await self._stop(key)
                if accepted:
                    with suppress(RuntimeError, TimeoutError, WebSocketDisconnect):
                        await asyncio.wait_for(ws.close(code=close_code), 1)

    @staticmethod
    async def _passive(ws, current, seconds):
        """Detect disappearance or unsolicited frames while the model sleeps."""
        receive = asyncio.create_task(ws.receive())
        wake = asyncio.create_task(current.wake.wait())
        stop = asyncio.create_task(current.stop.wait())
        tasks = receive, wake, stop
        try:
            done, _ = await asyncio.wait(tasks, timeout=seconds, return_when=asyncio.FIRST_COMPLETED)
            if stop in done:
                return CLOSE_LEASE
            if receive in done:
                frame = receive.result()
                return 1000 if frame.get("type") == "websocket.disconnect" else CLOSE_PROTOCOL
            return None
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
                with suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError):
                    await task

    async def _run_life(self, ws, current, token_hash):
        key, state = current.actor["id"], current.life_state
        job, autonomous = None, None
        close_code = CLOSE_LEASE
        try:
            while not current.stop.is_set():
                current.wake.clear()
                async with self.lock:
                    row = await self._leased(token_hash)
                    if row is None or self.active.get(key) is not current or current.stop.is_set():
                        return CLOSE_LEASE
                    current.actor = actor = self._live_actor(row, True)
                    values = await self.on_actor(actor, {"type": "life_snapshot"})
                    if values is None:
                        return CLOSE_RETRY
                    job = await self.imagination.next_job(actor)
                    epoch = current.life_epoch
                    delay = AUTH_REFRESH
                    if job is not None:
                        if job.mode == "dialogue":
                            await self.life.view(actor, state, running=current.life_enabled, replying=True)
                    elif current.life_enabled:
                        autonomous, delay = await self.life.tick(actor, state, values)
                    else:
                        await self.life.view(actor, state, running=False)

                    turn = job or autonomous
                    if turn is not None:
                        context = {
                            "world": _optional_context_text(values["world"], 80, "XLOP WORLD"),
                            "name": _optional_context_text(actor["name"], 24, "Společník"),
                            "personality": _optional_context_text(actor["personality"], 160, ""),
                            **turn.context,
                        }
                        rid = secrets.token_urlsafe(12)
                        packet = {"type": "context", "version": 3, "mode": turn.mode,
                                  "requestId": rid, "context": context}
                        async def send():
                            await asyncio.wait_for(ws.send_json(packet), 3)
                        if job is not None:
                            if not await self.imagination.send_job(actor, job, send):
                                await self.imagination.drop_job(actor, job)
                                job = None
                                continue
                        elif not await self.imagination.send_autonomous(actor, send):
                            await self.life.defer(actor, state, autonomous)
                            autonomous = None
                            continue
                if turn is None:
                    stop_reason = await self._passive(ws, current, min(AUTH_REFRESH, delay))
                    if stop_reason is not None:
                        return stop_reason
                    continue
                try:
                    frame = await self._frame(ws, current)
                    if frame is None:
                        return CLOSE_LEASE
                    _check_envelope(frame, rid)
                except (ValueError, RecursionError):
                    close_code = CLOSE_PROTOCOL
                    return CLOSE_PROTOCOL
                status, reason = "rejected", "invalid"
                try:
                    proposal = _validate_v2_proposal(
                        frame, rid, turn.mode, context, allow_evolution=autonomous is not None and job is None
                    )
                except (ValueError, RecursionError):
                    proposal = None
                async with self.lock:
                    row = await self._leased(token_hash)
                    if row is None or self.active.get(key) is not current or current.stop.is_set():
                        return CLOSE_LEASE
                    now = time.monotonic()
                    self._prune(self.action_windows, ACTION_WINDOW, now)
                    if proposal is not None:
                        if autonomous is not None and (not current.life_enabled or current.life_epoch != epoch):
                            reason = "disabled"
                        elif proposal["type"] != "idle" and not self._spend(
                                self.action_windows.setdefault(key, deque()), MAX_ACTIONS, ACTION_WINDOW, now):
                            reason = "rate_limit"
                        elif job is not None:
                            updated = None

                            async def mind_effect(conn, active_job, event):
                                nonlocal updated
                                updated = await self.life.mind.update(conn, actor, 0, time.time(),
                                    event=MindEvent(event, f"{active_job.id}:{event}"))

                            if state.mind_clock is not None and current.life_enabled and current.life_epoch == epoch:
                                status = await self.imagination.finish_job(actor, job, proposal, mind_effect=mind_effect)
                            else:
                                status = await self.imagination.finish_job(actor, job, proposal)
                            if status == "applied" and updated is not None:
                                state.mind = updated
                            reason = status if status in {"applied", "idle"} else "not_applied"
                            # If a consent change or timeout removed this job, no
                            # reply can be committed or synthesized.
                            await self.imagination.drop_job(actor, job)
                            job = None
                        else:
                            values = await self.on_actor(actor, {"type": "life_snapshot"})
                            if values is not None:
                                status, reason = await self.life.finish(actor, state, autonomous, proposal, values)
                    if job is not None:
                        await self.imagination.drop_job(actor, job)
                        job = None
                    if autonomous is not None:
                        if current.life_enabled and current.life_epoch == epoch:
                            self.life.note_result(state, autonomous, status)
                        self.life.release(actor)
                        autonomous = None
                    await self.life.view(actor, state, running=current.life_enabled)
                await asyncio.wait_for(ws.send_json({
                    "type": "result", "requestId": rid, "status": status, "reason": reason,
                }), 3)
        except TimeoutError:
            close_code = CLOSE_RETRY
            raise
        except WebSocketDisconnect:
            close_code = 1000
            raise
        finally:
            with CancelScope(shield=True):
                if autonomous is not None:
                    self.life.release(current.actor)
                if job is not None:
                    await self.imagination.drop_job(
                        current.actor, job, "offline" if close_code in {1000, CLOSE_LEASE} else "timeout")
        return CLOSE_LEASE
