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

from .map_data import DEFAULT_WORLD_PATH, WorldMap, core_coordinate, load_world
from .storage import Player, PostgresStore, Store
from .events import event_envelope
from .explorer import DONE as QUEST_DONE, Explorer
from .combat_engine import FULL_MASK, TOTAL as COMBAT_TOTAL
from .dream_combat import CombatEncounter, inside_castle
from .dream_state import DreamProgress
from .dream_land import BITS as DREAM_BITS, PORTAL as DREAM_PORTAL, SLOTS as DREAM_SLOTS

MAX_PEERS = 32
MAX_FRAME_BYTES = 4096
MAX_MESSAGE_RATE = 40
JOIN_TIMEOUT = 10.0
MOVE_INTERVAL = 0.125
CHAT_COUNT = 5
CHAT_WINDOW = 10.0
ACCOUNT_POLL = 2.0
MAX_AI = 16
AI_MOVE_INTERVAL = 1.0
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
    token: str | None = None
    overload: asyncio.Event = field(default_factory=asyncio.Event)
    attempted_moves_at: float = float("-inf")
    chats_at: deque[float] = field(default_factory=deque)
    life_state: str = "idle"
    goal_label: str | None = None
    ai_role: str | None = None
    genesis: bool = False
    evolution: bool = False
    infinite: bool = False
    infinite_chunks: dict = field(default_factory=dict)
    civilization: bool = False
    civilization_inventory: list = field(default_factory=list)
    civilization_at: deque[float] = field(default_factory=deque)
    building_at: deque[float] = field(default_factory=deque)
    dream: bool = False
    dream_combat: bool = False
    combat_engine: bool = False
    combat: CombatEncounter | None = None
    combat_training: bool = False
    training: CombatEncounter | None = None
    combat_at: deque[float] = field(default_factory=deque)
    dream_progress: DreamProgress = field(default_factory=DreamProgress)
    dream_at: deque[float] = field(default_factory=deque)
    dream_hints_at: deque[float] = field(default_factory=deque)
    dream_hint_context: tuple | None = None
    quest_stage: int | None = None
    quest_at: deque[float] = field(default_factory=deque)
    followed: str | None = None
    evolution_chunks: dict = field(default_factory=dict)
    regions: dict = field(default_factory=dict)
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
    def __init__(self, world: WorldMap, store: Store, clock: Callable[[], float], identity=None, genesis_state=None, evolution_state=None, infinite_state=None, civilization=None, explorer=None, dream=None) -> None:
        self.civilization = civilization
        self.explorer = explorer
        self.dream = dream
        self.world, self.store, self.clock = world, store, clock
        self.lock = asyncio.Lock()
        self.connected: dict[str, Peer] = {}
        self.combat_active: set[Peer] = set()
        self.combat_wake = asyncio.Event()
        self.companions: dict[str, Peer] = {}
        self.identity = identity
        self.world_id = identity.world_id if identity else None
        self.open_sockets = 0
        self.genesis_state = genesis_state
        self.region_metadata: dict[str, dict] = {}
        self.infinite = None
        self.frontier = None
        if evolution_state:
            from .frontier import Frontier
            self.frontier = Frontier(world.evolution, evolution_state, self)
        if infinite_state:
            from .infinite_presence import InfinitePresence
            self.infinite = InfinitePresence(infinite_state, self)

    def snapshot(self) -> list[dict[str, Any]]:
        people = [peer.player.public() for peer in self.connected.values() if peer.player is not None]
        ai = [peer.player.public() | {"life_state": peer.life_state, "goal_label": peer.goal_label}
              | ({"role": peer.ai_role} if peer.ai_role else {})
              for peer in self.companions.values() if peer.player is not None]
        return people + ai

    def broadcast(self, message: dict[str, Any], *, except_peer: Peer | None = None) -> None:
        for peer in self.connected.values():
            if peer is not except_peer:
                peer.send(message)

    def broadcast_players(self, *, except_peer: Peer | None = None) -> None:
        people = self.snapshot()
        for peer in self.connected.values():
            if peer is not except_peer:
                peer.send({"type": "players", "players": self.visible_players(peer, people)})

    def visible_players(self, peer, people):
        signed = []
        if self.infinite:
            legacy = []
            for p in people:
                if core_coordinate(p["x"], p["y"]):
                    legacy.append(p)
                elif peer.infinite and (
                    p["id"] == peer.player.id or (
                        (where := self.infinite.engine.region_at(p["x"], p["y"])) is not None
                        and where.id in self.infinite.outline
                    )
                ):
                    signed.append(p)
            people = legacy
        if peer.evolution:
            # Undiscovered frontier guest coordinates are local information.
            return signed + [p for p in people if p["x"] < 64 or p["id"] == peer.player.id
                    or (region := self.world.evolution.region_at(p["x"], p["y"])) is not None
                    and region.id in self.frontier.outline]
        if peer.genesis:
            return [p for p in people if not self.frontier or p["x"] < 64]
        if not self.world.genesis:
            return people
        return [p for p in people if p["x"] < self.world.width - 1]

    async def area(self, x, y, actor=None, *, reconcile=False):
        """Generate only chunks near an authoritative position; no client-supplied path."""
        if self.frontier and actor is not None:
            viewer = self.connected.get(actor.id)
            if actor.kind == "ai" or viewer and viewer.evolution:
                await self.frontier.arrive(actor, x, y, reconcile=reconcile)
        if not self.world.genesis or x < self.world.width - 3 or x >= 64:
            return
        engine = self.world.genesis
        local = engine.region_at(x, y)
        if local and actor and actor.kind in {"ai", "human"}:
            previous = self.region_metadata.get(local.id)
            # One idempotent database write per character and cross-region entry.
            before = engine.region_at(actor.x, actor.y)
            if reconcile or before is None or before.id != local.id or previous is None:
                self.region_metadata[local.id] = await self.genesis_state.discover(local.id, actor.id, actor.kind)
                if self.frontier and self.region_metadata[local.id] != previous:
                    self.frontier.send_overview()
        chunks = {}
        for nearby in (x, x - 3, x + 3):
            chunk = engine.chunk_at(nearby, y)
            if chunk:
                chunks[chunk.id] = chunk
        for chunk in chunks.values():
            if chunk.id not in self.region_metadata:
                self.region_metadata[chunk.id] = await self.genesis_state.read(chunk.id)
            self.send_region(chunk)

    def send_region(self, chunk):
        metadata = self.region_metadata[chunk.id]
        message = None
        for peer in self.connected.values():
            if not peer.genesis or peer.regions.get(chunk.id) == metadata:
                continue
            if message is None:
                message = {"type": "region", "region": chunk.public() | metadata}
            peer.regions[chunk.id] = metadata
            peer.send(message)

    async def name_region(self, peer, data, cookie):
        player = peer.player
        if (not peer.genesis or player is None or player.kind != "human"
                or set(data) != {"type", "name", "region_id"} or not isinstance(data["name"], str)
                or not peer.token or cookie != peer.token):
            peer.error("invalid_region_name", "Pouze přihlášený hráč může pojmenovat navštívené místo.")
            return
        profile = await self.identity.resolve(peer.token)
        if not profile or profile["id"] != player.id:
            peer.error("invalid_region_name", "Přihlášení už není platné.")
            return
        if self.infinite and peer.infinite and not core_coordinate(player.x, player.y):
            try:
                saved = await self.infinite.rename(player, data)
            except ValueError:
                saved = False
            if not saved:
                peer.error("invalid_region_name", "Název se nepodařilo uložit.")
            return
        if self.frontier and peer.evolution and player.x >= 64:
            try:
                saved = await self.frontier.rename(peer, data)
            except ValueError:
                saved = False
            if not saved:
                peer.error("invalid_region_name", "Název se nepodařilo uložit.")
            return
        chunk = self.world.genesis.chunk_at(player.x, player.y)
        if chunk is None or data["region_id"] != chunk.id:
            peer.error("invalid_region_name", "Pojmenovat lze pouze oblast, ve které právě stojíš.")
            return
        try:
            result = await self.genesis_state.annotate(chunk.id, player.id, player.kind, name=data["name"])
        except ValueError:
            result = None
        if not result:
            peer.error("invalid_region_name", "Název se nepodařilo uložit.")
            return
        self.region_metadata[chunk.id] = result
        self.send_region(chunk)
        if self.frontier:
            self.frontier.send_overview()

    async def leave(self, peer: Peer) -> None:
        async with self.lock:
            player = peer.player
            if player is not None and self.connected.get(player.id) is peer:
                if self.explorer and peer.quest_stage is not None:
                    self.explorer.remember(player, peer.quest_stage)
                del self.connected[player.id]
                self._end_combat(peer, notify=False)
                self.broadcast_players()

    async def validate_session(self, peer: Peer) -> bool:
        if peer.token is None:
            return True
        assert self.identity is not None
        profile = await self.identity.resolve(peer.token)
        async with self.lock:
            player = peer.player
            if (not profile or not player or profile["id"] != player.id
                    or self.connected.get(player.id) is not peer):
                return False
            if (player.nickname, player.avatar) != (profile["nickname"], profile["avatar"]):
                peer.player = replace(player, nickname=profile["nickname"], avatar=profile["avatar"])
                self.broadcast_players()
            return True

    async def companion_action(self, actor: dict, action: dict) -> dict | None:
        # Only the authenticated in-process CompanionService invokes this seam.
        # This block performs deterministic collision and action checks; it
        # never contacts the bridge or the model.
        async with self.lock:
            actor_id, kind = actor["id"], action["type"]
            if actor["worldId"] != self.world_id or actor["kind"] != "ai":
                return None
            if kind == "disconnect":
                if self.companions.pop(actor_id, None) is not None:
                    if self.frontier:
                        for viewer in self.connected.values():
                            if viewer.followed == actor_id:
                                viewer.followed = None
                                self.frontier.sync(viewer)
                    self.broadcast_players()
                return None
            peer = self.companions.get(actor_id)
            if kind == "connect":
                if peer or len(self.companions) >= MAX_AI or actor_id in self.connected:
                    return None
                owner = self.connected.get(actor["ownerId"])
                near_x, near_y = ((owner.player.x, owner.player.y)
                                  if owner and owner.player else self.world.spawn)
                occupied = {(p["x"], p["y"]) for p in self.snapshot()}
                # Prefer a distinct nearby tile so the owner and companion stay
                # visibly separate when the companion first appears.
                nearby = ((near_x + dx, near_y + dy)
                          for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0)))
                saved = (action.get("x"), action.get("y"))
                tile = saved if (all(type(v) is int for v in saved) and saved not in occupied
                                 and self.world.passable(*saved)) else None
                if tile is None:
                    tile = next((p for p in nearby if p not in occupied and self.world.passable(*p)), None)
                if tile is None:
                    tile = next(((x, y) for y in range(self.world.height)
                                 for x in range(self.world.width)
                                 if (x, y) not in occupied and self.world.passable(x, y)), None)
                    if tile is None:
                        return None
                peer = Peer(player=Player(actor_id, actor["name"], *tile, "ai", actor["avatar"]),
                            ai_role=actor.get("role"))
                self.companions[actor_id] = peer
                await self.area(*tile, peer.player, reconcile=True)
                self.broadcast_players()
            if peer is None or peer.player is None:
                return None
            player = peer.player
            if (player.nickname, player.avatar) != (actor["name"], actor["avatar"]):
                peer.player = player = replace(player, nickname=actor["name"], avatar=actor["avatar"])
                self.broadcast_players()
            if kind == "life_evolution_proposal" and self.frontier:
                try:
                    accepted = await self.frontier.propose(player, action["category"], action["value"])
                except ValueError:
                    accepted = False
                return {"accepted": accepted}
            if kind == "life_region_refresh" and self.world.genesis:
                chunk = self.world.genesis.chunk_at(player.x, player.y)
                if chunk:
                    self.region_metadata[chunk.id] = await self.genesis_state.read(chunk.id)
                    self.send_region(chunk)
                return {"accepted": True}
            if kind == "life_status":
                peer.life_state, peer.goal_label = action["status"], action["label"]
                self.broadcast_players()
                return {"accepted": True}
            def occupied_tiles():
                return {(p["x"], p["y"]) for p in self.snapshot() if p["id"] != actor_id}
            if kind == "life_build_offer" and self.civilization and self.civilization.builder:
                return {"offer": await self.civilization.builder.offer(actor, occupied_tiles() | {(player.x, player.y)})}
            if kind == "life_build" and self.civilization and self.civilization.builder:
                built = await self.civilization.builder.construct(
                    actor, action["offer"], action["goal_id"], occupied_tiles() | {(player.x, player.y)},
                    on_insert=action.get("on_insert"))
                if built:
                    for viewer in self.connected.values():
                        if not viewer.civilization or not viewer.player:
                            continue
                        where = self.civilization.engine.region_at(viewer.player.x, viewer.player.y)
                        if where and where.id == action["offer"].region:
                            await self.sync_civilization(viewer)
                return {"accepted": built}
            if kind in {"connect", "context", "life_snapshot"}:
                if self.frontier:
                    self.frontier.warm(player.x, player.y)
                return {
                    **({"occupied": occupied_tiles()} if kind == "life_snapshot" else {}),
                    "world": self.world.data["name"],
                    "x": player.x,
                    "y": player.y,
                    "exits": [{"dx": dx, "dy": dy} for dx, dy in
                              ((1, 0), (0, 1), (-1, 0), (0, -1))
                              if (target := self.world.target(player.x, player.y, dx, dy)) != (player.x, player.y)
                              and self.world.passable(*target)],
                }
            now = self.clock()
            if kind in {"move", "life_move"} and set(action) == (
                    {"type", "dx", "dy", "persist"} if kind == "life_move" else {"type", "dx", "dy"}):
                dx, dy = action["dx"], action["dy"]
                if (type(dx) is not int or type(dy) is not int or abs(dx) + abs(dy) != 1
                        or now - peer.attempted_moves_at < AI_MOVE_INTERVAL):
                    return {"accepted": False}
                peer.attempted_moves_at = now
                target = self.world.target(player.x, player.y, dx, dy)
                if target == (player.x, player.y):
                    return {"accepted": False}
                if self.frontier:
                    self.frontier.warm(*target)
                if not self.world.passable(*target) or (kind == "life_move" and target in occupied_tiles()):
                    return {"accepted": False}
                if kind == "life_move":
                    await action["persist"]()
                await self.area(*target, player)
                peer.player = replace(player, x=target[0], y=target[1])
                if self.frontier:
                    self.frontier.sync_actor(actor_id)
                self.broadcast_players()
                return {"accepted": True}
            return {"accepted": False}

    def broadcast_chat(self, player: Player, text: str) -> None:
        packet = {
            "type": "chat", "playerId": player.id,
            "nickname": player.nickname, "text": text,
        }
        if player.kind != "guest" and self.world_id:
            packet.update(
                kind=player.kind,
                event=event_envelope(self.world_id, player.id, player.kind, "chat", {"text": text}),
            )
        self.broadcast(packet)

    async def dispatch(self, peer: Peer, data: dict[str, Any], cookie: str | None = None) -> None:
        async with self.lock:
            kind = data.get("type")
            if peer.player is None:
                if kind != "join":
                    peer.error("join_required", "Join Gemma Village first.")
                else:
                    await self.join(peer, data, cookie)
            elif kind == "move":
                await self.move(peer, data)
            elif kind == "chat":
                await self.chat(peer, data)
            elif kind=="dream_combat_enable" and peer.dream and self.dream.combat_enabled and (
                set(data)=={"type"} or (
                    self.dream.combat_engine and data.get("engine") is True and
                    (set(data)=={"type","engine"} or set(data)=={"type","engine","arena"} and data["arena"] is True)
                )
            ):
                if not peer.dream_combat:
                    peer.combat_engine = data.get("engine") is True
                    peer.combat_training = data.get("arena") is True
                    peer.dream_combat = True
                    await self.sync_combat(peer)
            elif peer.combat_training and kind in ("dream_training_start","dream_training_stop"):
                self.training_action(peer,data)
            elif peer.dream_combat and (kind in ("dream_strike","dream_claim") or
                    peer.combat_engine and kind in ("dream_equip","dream_reload","dream_guard")):
                await self.combat_action(peer,data)
            elif peer.dream and kind in ("dream_enter","dream_leave","dream_inspect","dream_solve","dream_finish"):
                await self.dream_action(peer,data)
            elif kind == "quest_step" and peer.quest_stage is not None:
                await self.quest_step(peer, data)
            elif kind == "civilization_inspect" and peer.civilization:
                await self.inspect_building(peer, data)
            elif kind in {"civilization_pickup", "civilization_drop"} and peer.civilization:
                await self.civilization_action(peer, data, cookie)
            elif kind == "name_region":
                await self.name_region(peer, data, cookie)
            elif kind == "follow_region" and peer.evolution:
                actor_id = data.get("actor_id")
                actor = self.companions.get(actor_id) if isinstance(actor_id, str) else None
                if (set(data) != {"type", "actor_id"} or (actor_id is not None and not (
                        actor and actor.player and self.visible_players(peer, [actor.player.public()])))):
                    peer.error("invalid_follow", "Tuto postavu nelze sledovat.")
                    return
                peer.followed = actor_id
                self.frontier.sync(peer)
            else:
                peer.error("unknown_message", "Unsupported message type.")

    async def quest_step(self, peer, data):
        if not within_window(peer.quest_at, self.clock(), 5, 10.0):
            peer.error("quest_rate", "Zkus to za chvíli.")
            return
        if set(data) != {"type"}:
            peer.error("quest_invalid", "Neplatná akce výpravy.")
            return
        stage = peer.quest_stage
        if stage != QUEST_DONE and not self.explorer.near(peer.player, stage):
            peer.error("quest_far", "Přistup k označenému místu.")
            return
        peer.quest_stage = await self.explorer.advance(peer.player, stage)
        peer.send({"type": "quest", "stage": peer.quest_stage})

    async def sync_civilization(self, peer, *, admit=False, broadcast=False, request_id=None):
        if not peer.civilization:
            return
        state = await self.civilization.view(peer.player, admit=admit)
        peer.civilization_inventory = state["inventory"]
        peer.send({**state, "request_id": request_id} if request_id else state)
        if broadcast and state["region"] is not None:
            for other in self.connected.values():
                if other is peer or not other.civilization or not other.player:
                    continue
                region = self.civilization.engine.region_at(other.player.x, other.player.y)
                if region and region.id == state["region"]:
                    other.send({**state, "inventory": other.civilization_inventory})

    async def inspect_building(self, peer, data):
        if not within_window(peer.building_at, self.clock(), 5, 10.0):
            peer.error("building_rate", "Zkus to za chvíli.")
            return
        error, result = await self.civilization.inspect_building(peer.player, data)
        if error:
            peer.error(error, "Neplatný požadavek." if error == "invalid_building"
                       else "Přistup blíž ke stavbě.")
        else:
            peer.send(result)

    async def civilization_action(self, peer, data, cookie):
        if not within_window(peer.civilization_at, self.clock(), 8, 10.0):
            peer.error("object_rate", "Zkus to za chvíli.")
            return
        player = peer.player
        if player.kind != "human" or not cookie or cookie != peer.token:
            peer.error("object_auth", "Pouze pro přihlášené hráče.")
            return
        account = await self.identity.resolve(cookie)
        if not account or account["id"] != player.id or self.connected.get(player.id) is not peer:
            peer.error("object_auth", "Přihlášení už není platné.")
            return
        error = await self.civilization.change(player, data)
        if error:
            peer.error(error, {
                "invalid_object": "Neplatná akce s předmětem.",
                "object_auth": "Přihlášení už není platné.",
                "object_distance": "Předmět není na dosah nebo už byl sebrán.",
                "object_region": "Předměty lze položit nebo sebrat jen v nové osadě.",
                "object_rate": "Zkus to za chvíli.",
                "object_budget": "Deník světa dosáhl limitu. Správce musí připravit archivaci.",
                "object_capacity": "Inventář nebo prostor osady je plný.",
                "object_missing": "Tento předmět nemáš.",
                "object_building": "Na této stavbě nic nepoložíš. Zkus vedlejší pole.",
            }[error])
            return
        await self.sync_civilization(peer, broadcast=True, request_id=data["request_id"])

    async def join(self, peer: Peer, data: dict[str, Any], cookie: str | None = None) -> None:
        peer.genesis = False
        peer.evolution = False
        peer.infinite = False
        peer.civilization = False
        wants_dream = data.get("dream") is True
        if wants_dream:
            data = {k:v for k,v in data.items() if k != "dream"}
        wants_quest = data.get("explorer") is True
        if wants_quest:
            data = {key: value for key, value in data.items() if key != "explorer"}
        wants_civilization = data.get("civilization") is True
        if wants_civilization:
            data = {key: value for key, value in data.items() if key != "civilization"}
        if data.get("infinite") is True:
            peer.infinite = self.infinite is not None and data.get("evolution") is True and data.get("genesis") is True
            data = {key: value for key, value in data.items() if key != "infinite"}
        peer.dream = wants_dream and peer.infinite and self.dream is not None
        peer.civilization = wants_civilization and peer.infinite and self.civilization is not None
        if data.get("evolution") is True:
            peer.evolution = self.frontier is not None and data.get("genesis") is True
            data = {key: value for key, value in data.items() if key != "evolution"}
        if data.get("genesis") is True:
            peer.genesis = self.world.genesis is not None
            data = {key: value for key, value in data.items() if key != "genesis"}
        if data.keys() - {"type", "nickname", "resumeToken"}:
            peer.error("invalid_join", "Unsupported join fields.")
            return
        token = None
        if data.keys() == {"type"} and self.identity is not None:
            profile = await self.identity.resolve(cookie)
            if profile is None:
                peer.error("auth_required", "Sign in before joining as a player.")
                return
            player_id = profile["id"]
            if player_id in self.connected:
                peer.error("session_active", "This player is already connected.")
                return
            x, y = await self.identity.position(player_id, self.world.spawn)
            if not self.world.passable(x, y):
                x, y = self.world.spawn
                await self.identity.move(player_id, x, y)
            player = Player(player_id, profile["nickname"], x, y, "human", profile["avatar"])
            peer.token = cookie
        elif "resumeToken" in data:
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

        if self.infinite and (data.keys() == {"type"} or "resumeToken" in data):
            signed = await self.infinite.state.get_position(player.id, player.kind)
            if signed is not None:
                if not peer.infinite:
                    peer.error("client_update_required", "Aktualizuj klienta pro návrat do nových pomezí.")
                    return
                if not self.world.passable(*signed):
                    peer.error("region_unavailable", "Uložená oblast není dostupná.")
                    return
                if self.dream and self.dream.land and self.dream.land.inside(*signed) and not peer.dream:
                    peer.error("client_update_required", "Aktualizuj klienta pro návrat do Snění.")
                    return
                player = replace(player, x=signed[0], y=signed[1])
        if self.frontier and not peer.evolution and player.x >= 64:
            peer.error("client_update_required", "Aktualizuj klienta pro návrat do rozšířeného světa.")
            return
        if self.world.genesis and not peer.genesis and player.x >= self.world.width - 1:
            peer.error("client_update_required", "Update the game client to resume outside Gemma Village.")
            return
        if peer.evolution:
            await self.frontier.initial_overview()
        if peer.infinite:
            await self.infinite.initial_overview()
        if wants_quest and self.explorer:
            peer.quest_stage = await self.explorer.load(player)
        if peer.dream and self.dream.land:
            peer.dream_progress = await self.dream.progress(player)
        peer.player = player
        self.connected[player.id] = peer
        peer.send({
            "type": "welcome", "selfId": player.id,
            **({"resumeToken": token} if token is not None else {}),
            **({"questStage": peer.quest_stage} if peer.quest_stage is not None else {}),
            **({"dreamCombat":True, **({"combatEngine":True,"combatTraining":True} if self.dream.combat_engine else {})}
               if peer.dream and self.dream.combat_enabled else {}),
            "protocolVersion": 1, "worldId": self.world_id,
            "world": {
                **self.world.payload(peer.genesis, peer.evolution, peer.infinite),
                "mayor": {**self.world.data["mayor"], "kind": "npc"},
            },
            "players": self.visible_players(peer, self.snapshot()),
        })
        await self.area(player.x, player.y, player, reconcile=True)
        if peer.genesis:
            for other in (*self.connected.values(), *self.companions.values()):
                if other is not peer and other.player:
                    await self.area(other.player.x, other.player.y)
        if peer.infinite:
            await self.infinite.arrived(player, player.x, player.y, reconcile=True)
            self.infinite.sync(peer)
        await self.sync_civilization(peer, admit=True, broadcast=True)
        if peer.dream and self.dream.land:
            peer.send(self.dream.packet(peer))
        if peer.evolution:
            self.frontier.send_overview(peer)
            self.frontier.sync(peer)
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
        old = peer.player
        x, y = self.world.target(old.x, old.y, dx, dy, evolve=peer.evolution, infinite=peer.infinite)
        if (x, y) == (old.x, old.y):
            peer.error("blocked", "Na pomezí vede jen vyznačený průchod.")
            return
        land = self.dream.land if self.dream else None
        if land and land.inside(x,y) and (
            not peer.dream or not land.inside(old.x,old.y) or
            ((x,y)==land.door and old.y>=land.door[1] and not peer.dream_progress.opened)
        ):
            peer.error("blocked", "Brána Snění je zavřená.")
            return
        new = replace(old, x=x, y=y)
        if peer.infinite:
            region = self.infinite.engine.region_at(x, y)
            if region and self.infinite.engine.dna(region) is None:
                availability = self.infinite.request(region, old.id, now)
                if availability == "limit":
                    peer.error("world_limit", "Limit otevřených oblastí tohoto světa byl dosažen.")
                else:
                    peer.error("region_preparing", "Oblast se připravuje. Zkus krok za chvíli.")
                return
        if peer.evolution:
            region = self.frontier.engine.region_at(x, y)
            if region is not None and self.frontier.engine.dna(region) is None:
                self.frontier.request(region)
                peer.error("region_preparing", "Oblast se připravuje. Zkus krok za chvíli.")
                return
        if not self.world.passable(new.x, new.y) or (self.world.genesis and not peer.genesis and new.x >= self.world.width - 1):
            peer.error("blocked", "You cannot walk there.")
            return
        if peer.combat and peer.combat.kills<COMBAT_TOTAL and (x,y)==peer.combat.chest:
            peer.error("blocked", "Pokladnici otevřeš až po poražení všech deseti strážců.")
            return
        across_infinite = peer.infinite and (
            not core_coordinate(old.x, old.y) or not core_coordinate(new.x, new.y))
        if across_infinite:
            if not await self.infinite.state.move_position(new.id, new.kind, new.x, new.y):
                peer.error("region_unavailable", "Polohu v pomezí se nepodařilo uložit.")
                return
            await self.infinite.arrived(old, new.x, new.y)
        elif new.kind == "human":
            await self.identity.move(new.id, new.x, new.y)
        else:
            await self.store.move_player(self.world.id, new)
        await self.area(new.x, new.y, peer.player)
        peer.player = new
        if peer.infinite:
            self.infinite.sync(peer)
        if peer.civilization and (self.civilization.engine.region_at(old.x, old.y)
                                  != self.civilization.engine.region_at(new.x, new.y)):
            await self.sync_civilization(peer, admit=True, broadcast=True)
        if self.frontier:
            self.frontier.sync_actor(new.id)
        self.broadcast_players()
        if peer.dream_combat:
            await self.sync_combat(peer)

    def _pause_combat(self, peer):
        self.combat_active.discard(peer)
        if not self.combat_active:
            self.combat_wake.clear()

    def _end_combat(self, peer, *, notify=True):
        self._pause_combat(peer)
        peer.training = None
        if peer.combat is not None:
            peer.combat = None
            if notify:
                peer.send({"type":"dream_combat_idle"})

    async def sync_combat(self, peer):
        land = self.dream.land
        p = peer.player
        if not land or not peer.dream_progress.opened or not inside_castle(land,p.x,p.y):
            self._end_combat(peer)
        elif peer.combat is None:
            defeated, claimed = await self.dream.combat_progress(p)
            peer.combat = CombatEncounter(land,claimed=claimed,defeated=defeated,engine=peer.combat_engine)
            if not claimed and defeated!=FULL_MASK:
                self.combat_active.add(peer)
                self.combat_wake.set()
            self._send_combat(peer)

    def _send_combat(self, peer):
        encounter = peer.training if peer.training is not None else peer.combat
        packet = encounter.snapshot(peer.player.x,peer.player.y)
        if peer.training is not None:
            completed = encounter.kills == COMBAT_TOTAL
            packet["training"] = "complete" if completed else "active"
            if completed:
                packet["phase"] = "claimed"
                packet["message"] = "Trénink dokončen. Relikvie zůstává beze změny."
        elif peer.combat_training and peer.player.kind == "human" and encounter.claimed:
            packet["training"] = "ready"
        peer.send(packet)

    def training_action(self, peer, data):
        if not within_window(peer.combat_at,self.clock(),14,2.0):
            return
        player, land, original = peer.player, self.dream.land, peer.combat
        if not (land and player.kind == "human" and original and original.claimed and
                peer.dream_progress.opened and inside_castle(land,player.x,player.y)):
            peer.error("dream_combat_training", "Aréna je dostupná uvnitř hradu po získání relikvie.")
            return
        if data["type"]=="dream_training_stop" and set(data)=={"type"}:
            if peer.training is not None:
                peer.training = None
                self._pause_combat(peer)
                self._send_combat(peer)
            return
        if (data["type"]!="dream_training_start" or set(data)!={"type","confirmed"} or
                data["confirmed"] is not True):
            peer.error("dream_combat_training", "Nejprve potvrď zahájení tréninku.")
            return
        if peer.training is not None and peer.training.kills < COMBAT_TOTAL:
            return  # Retries cannot refill ammo or revive guards mid-round.
        peer.training = CombatEncounter(land,engine=True)
        self.combat_active.add(peer)
        self.combat_wake.set()
        self._send_combat(peer)

    async def combat_action(self, peer, data):
        now = self.clock()
        if not within_window(peer.combat_at,now,14 if peer.combat_engine else 8,2.0):
            return
        kind = data["type"]
        face = data.get("facing")
        allowed = {"type","facing"} if kind=="dream_strike" and "facing" in data else {"type"}
        if kind=="dream_equip":
            allowed = {"type","weapon"}
        if (set(data)!=allowed or ("facing" in data and face not in ("up","down","left","right")) or
                (kind=="dream_equip" and data.get("weapon") not in ("sword","auto","photon"))):
            peer.error("dream_combat_invalid", "Neplatná bojová akce.")
            return
        p, practice = peer.player, peer.training
        encounter = practice if practice is not None else peer.combat
        if not encounter or not peer.dream_progress.opened or not inside_castle(self.dream.land,p.x,p.y):
            peer.error("dream_combat_unavailable", "Úkol začíná až za otevřenou runovou branou.")
            return
        defeated, claimed = encounter.defeated, encounter.claimed
        if kind=="dream_claim":
            if practice is not None:
                peer.error("dream_combat_training", "Trénink nedává další relikvii.")
                return
            if not encounter.claim(p.x,p.y):
                peer.error("dream_combat_chest", "Poraž deset strážců a přistup k truhle.")
                return
        elif kind=="dream_equip":
            if not encounter.arm(data["weapon"]): return
        elif kind=="dream_reload":
            if not encounter.reload(now): return
        elif kind=="dream_guard":
            if not encounter.guard(now): return
        elif encounter.strike(p.x,p.y,now,face) in ("cooldown","unavailable"):
            return
        if practice is None and (defeated,claimed)!=(encounter.defeated,encounter.claimed):
            try:
                persisted = await self.dream.save_combat(p,encounter)
            except DatabaseError:
                persisted = False
            if not persisted:
                peer.combat = CombatEncounter(self.dream.land,claimed=claimed,defeated=defeated,engine=peer.combat_engine)
                peer.error("dream_combat_storage", "Bojový postup se teď nepodařilo uložit.")
                self._send_combat(peer)
                return
        if encounter.kills==COMBAT_TOTAL:
            self._pause_combat(peer)
        self._send_combat(peer)

    async def combat_loop(self):
        while True:
            await self.combat_wake.wait()
            await asyncio.sleep(.2)
            async with self.lock:
                for peer in tuple(self.combat_active):
                    encounter, p = peer.training or peer.combat, peer.player
                    if encounter is None or p is None or peer.overload.is_set():
                        self._end_combat(peer,notify=False)
                        continue
                    previous = encounter.knockouts
                    if not encounter.tick(p.x,p.y,self.clock()):
                        continue
                    if peer.training is None and encounter.knockouts!=previous:
                        land = self.dream.land
                        x, y = land.door[0], land.door[1]-1
                        try:
                            moved=await self.infinite.state.move_position(p.id,p.kind,x,y)
                        except DatabaseError:
                            moved=False
                        if moved:
                            peer.player = replace(p,x=x,y=y)
                            self.infinite.sync(peer)
                            if self.frontier:
                                self.frontier.sync_actor(p.id)
                            self.broadcast_players()
                    self._send_combat(peer)

    async def dream_action(self, peer, data):
        dream = self.dream
        if not dream.land:
            peer.error("dream_unavailable", "Snění zatím není k dispozici.")
            return
        if not within_window(peer.dream_at,self.clock(),7,10):
            peer.error("dream_rate","S další akcí chvíli počkej.")
            return
        land,p,progress = dream.land,peer.player,peer.dream_progress
        kind = data["type"]
        inside = land.inside(p.x,p.y)

        def near(at):
            return abs(p.x-at[0])+abs(p.y-at[1])<=1

        def update(text):
            peer.send(dream.packet(peer,message=text))

        if kind in ("dream_enter","dream_leave") and set(data)=={"type"}:
            entering = kind=="dream_enter"
            if entering == inside or not near(DREAM_PORTAL if entering else land.exit):
                update("Přistup k označenému průchodu.")
                return
            x,y = land.exit if entering else DREAM_PORTAL
            if not self.world.passable(x,y) or not await self.infinite.state.move_position(p.id,p.kind,x,y):
                update("Průchod teď není dostupný.")
                return
            await self.infinite.arrived(p,x,y)
            peer.player = replace(p,x=x,y=y)
            peer.attempted_moves_at = self.clock()
            self.infinite.sync(peer)
            if self.frontier:
                self.frontier.sync_actor(p.id)
            await self.sync_civilization(peer)
            self.broadcast_players()
            update("Vítej ve Snění." if entering else "Vrátil ses do Gemma Village.")
            if peer.dream_combat:
                await self.sync_combat(peer)
            return
        if not inside:
            update("Tato akce patří dovnitř Snění.")
            return
        if kind == "dream_inspect" and set(data)=={"type","site"}:
            key = data["site"]
            if type(key) is not str or key not in DREAM_SLOTS or not near(land.point(DREAM_SLOTS[key])):
                update("Přistup ke svědkovi.")
                return
            site = next(s for s in land.plan["sites"] if s["slot"]==key)
            if not progress.clues & DREAM_BITS[key]:
                peer.dream_progress = await dream.save(p,replace(progress,clues=progress.clues|DREAM_BITS[key]))
            update(site["actor"]["name"] + ": " + site["actor"]["line"])
            return
        if kind == "dream_solve" and set(data)=={"type","runes"}:
            if not near(land.door):
                update("Přistup k bráně.")
            elif progress.opened:
                update("Brána je pro tebe už otevřená.")
            elif progress.clues!=7:
                update("Nejdřív si vyslechni všechny tři svědky.")
            elif data["runes"]!=land.plan["order"]:
                update("Tohle pořadí bránu neotevřelo.")
            else:
                peer.dream_progress = await dream.save(p,replace(progress,opened=True))
                update("Brána se otevřela. Uvnitř čeká závěr příběhu.")
            return
        if kind == "dream_finish" and set(data)=={"type"}:
            if not progress.opened or not near(land.point(land.finale)):
                update("Závěr čeká za otevřenou branou.")
                return
            first = not dream.resolved
            if not progress.done:
                peer.dream_progress = await dream.save(p,replace(progress,done=True))
            update(land.plan["ending"])
            if first:
                for other in self.connected.values():
                    if other is not peer and other.dream and land.inside(other.player.x,other.player.y):
                        other.send(dream.packet(other))
            return
        update("Neplatná akce Snění.")

    def dream_hint(self,peer,level):
        dream = self.dream
        now = self.clock()
        if not within_window(peer.dream_hints_at,now,4,12):
            peer.error("dream_hint_rate","Na další soukromou nápovědu chvíli počkej.")
            return
        p = peer.player
        context = (p.x,p.y,peer.dream_progress)
        if level==0 and peer.dream_hint_context==context:
            level = 1  # More concrete on repeat; never reveal the answer implicitly.
        peer.dream_hint_context = context
        lines = dream.hints(peer,level)
        def reply(line, source="fallback"):
            peer.send({"type":"dream_hint","text":line,"source":source})
        hint_url = dream.hint_url or dream.author_url
        if (len(lines)<2 or not hint_url or (self.companions and not dream.hint_url) or
                (dream.worker and not dream.worker.done()) or
                (dream.hint_task and not dream.hint_task.done()) or now-dream.last_hint<20):
            reply(lines[0])
            return
        from .dream_blueprint import choose_hint
        original,original_progress = peer.player,peer.dream_progress
        dream.last_hint = now
        async def run():
            choice = await choose_hint(hint_url,dream.model,lines)
            if self.connected.get(original.id) is peer:
                if peer.player == original and peer.dream_progress == original_progress:
                    reply(lines[choice if choice is not None else 0],"gemma" if choice is not None else "fallback")
                else:
                    reply(dream.hints(peer,level)[0])
        dream.hint_task = asyncio.create_task(run())

    async def chat(self, peer: Peer, data: dict[str, Any]) -> None:
        clean = normalized_chat(data.get("text")) if set(data) == {"type", "text"} else None
        if clean is None:
            peer.error("invalid_chat", "Use a single line of 1–200 characters.")
            return
        if not within_window(peer.chats_at, self.clock(), CHAT_COUNT, CHAT_WINDOW):
            peer.error("chat_rate", "Wait a few seconds before sending another message.")
            return
        assert peer.player is not None
        if clean.casefold().startswith(("/napoveda","/nápověda")):
            command = (clean.casefold().replace("nápověda","napoveda")
                       .replace("dál","dal").replace("řešení","reseni"))
            levels = {"/napoveda":0,"/napoveda dal":1,"/napoveda reseni":2}
            if command not in levels:
                peer.error("dream_hint_command", "Použij /napoveda, /napoveda dal nebo /napoveda reseni.")
            elif not peer.dream or not self.dream.land:
                peer.error("dream_unavailable", "Snění zatím není k dispozici.")
            else:
                self.dream_hint(peer,levels[command])
            return
        self.broadcast_chat(peer.player, clean)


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
        if not await hub.validate_session(peer):
            return 1008
        cookie = ws.cookies.get(hub.identity.cookie_name) if hub.identity else None
        await hub.dispatch(peer, data, cookie)


async def watch_session(hub: Hub, peer: Peer) -> int:
    while True:
        await asyncio.sleep(ACCOUNT_POLL)
        if not await hub.validate_session(peer):
            return 1008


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

    # Routers are registered once at construction, not on lifespan restart.
    from .identity import IdentityService
    from .companions import CompanionService
    from .imagination import Imagination
    from .life import Life

    dsn = os.getenv("DATABASE_URL")
    configured_store = store if store is not None else (PostgresStore(dsn) if dsn else None)
    identity = None
    companion = None
    imagination = None
    life = None

    async def on_actor(actor: dict, action: dict) -> dict | None:
        return await app.state.hub.companion_action(actor, action)

    if isinstance(configured_store, PostgresStore):
        cookie_secure = (os.getenv("COOKIE_SECURE") == "1"
                         or any(origin.startswith("https://") for origin in origins))
        identity = IdentityService(configured_store, origins, secure_cookie=cookie_secure)
        imagination = Imagination(configured_store, identity)
        life = Life(configured_store, identity, on_actor, imagination)
        companion = CompanionService(configured_store, identity, origins, on_actor, "Gemma Village",
                                     imagination=imagination, life=life)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        world = load_world(map_path or Path(os.getenv("WORLD_PATH", DEFAULT_WORLD_PATH)))
        if configured_store is None:
            raise RuntimeError("DATABASE_URL is required")
        genesis_state = evolution_state = infinite_state = civilization = explorer = dream = None
        try:
            await configured_store.initialize(world)
            if identity is not None:
                await identity.initialize(world.id)
                await companion.initialize()
                from .genesis import Genesis, HEIGHT, VILLAGE_WIDTH
                from .genesis_state import GenesisState
                if (world.id == "gemma-village" and (world.width, world.height) == (VILLAGE_WIDTH, HEIGHT)
                        and world.tiles == load_world(DEFAULT_WORLD_PATH).tiles):
                    genesis_state = GenesisState(configured_store, identity)
                    seed = await genesis_state.initialize(os.getenv("WORLD_GENESIS_SEED") or None)
                    world = world.with_genesis(Genesis(seed))
                    from .evolution import Evolution
                    from .evolution_state import EvolutionState, local_dna_provider
                    engine = Evolution(hashlib.sha256(f"{identity.world_id}:{seed}".encode()).hexdigest())
                    endpoint = os.getenv("WORLD_DNA_OLLAMA_URL")
                    local = local_dna_provider(endpoint, os.getenv("WORLD_DNA_MODEL", "gemma3:1b")) if endpoint else None
                    provider = None
                    if local:
                        inference_lock = asyncio.Lock()

                        async def provider(region):
                            if inference_lock.locked():
                                return None
                            async with inference_lock:
                                return await local(region)

                    evolution_state = EvolutionState(configured_store, identity, engine, provider)
                    await evolution_state.initialize()
                    world = world.with_evolution(engine)
                    from .infinite import Infinite
                    from .infinite_state import InfiniteState
                    infinite_engine = Infinite(engine.seed, radius=int(os.getenv("WORLD_INFINITE_RADIUS", "2")))
                    # Reuse the same provider without allowing the two generations
                    # to run private-model inference simultaneously.
                    infinite_state = InfiniteState(configured_store, identity, infinite_engine, provider,
                                                   region_cap=int(os.getenv("WORLD_INFINITE_CAP", "32")))
                    await infinite_state.initialize()
                    world = world.with_infinite(infinite_engine)
                    from .civilization import Civilization
                    civilization = Civilization(infinite_state)
                    await civilization.initialize()
                    from .construction import Builder
                    civilization.builder = Builder(civilization, os.getenv("WORLD_AUTOBUILD_ACTOR_ID"))
                    await civilization.builder.initialize()
                await imagination.initialize()
                if civilization:
                    await civilization.initialize_ideas()
                imagination.civilization = civilization
                life.builder = civilization.builder if civilization else None
                await life.initialize(world, genesis_state)
                if infinite_state:
                    from .planet import initialize_planet
                    planet = await initialize_planet(configured_store, identity.world_id, world.id,
                                                     infinite_state.engine.bounds)
                    world = world.with_planet(planet)
                    life.world = world
                    from .dream_state import DreamState
                    dream = DreamState(infinite_state)
                    await dream.initialize()

                companion.world_name = world.data["name"]
            if Explorer.available(world) and tuple(world.data['tiles']) == load_world(DEFAULT_WORLD_PATH).tiles:
                explorer = Explorer(world, identity, configured_store)
                await explorer.initialize()
        except DatabaseError:
            raise RuntimeError("PostgreSQL initialization failed") from None
        app.state.hub = Hub(world, configured_store, clock, identity, genesis_state, evolution_state, infinite_state, civilization, explorer, dream)
        if dream and os.getenv("WORLD_DREAM_ENABLED")=="1":
            dream.worker = asyncio.create_task(dream.prepare_once(app.state.hub,filename=os.getenv("WORLD_DREAM_BLUEPRINT_PATH","")))
        combat_worker = asyncio.create_task(app.state.hub.combat_loop()) if dream and dream.combat_enabled else None
        try:
            yield
        finally:
            if combat_worker:
                combat_worker.cancel()
                await asyncio.gather(combat_worker,return_exceptions=True)
            if dream:
                tasks = [t for t in (dream.worker,dream.hint_task) if t]
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks,return_exceptions=True)
            if app.state.hub.infinite:
                await app.state.hub.infinite.close()
            if app.state.hub.frontier:
                await app.state.hub.frontier.close()
                await evolution_state.close()

    app = FastAPI(title="XLOP WORLD", version="0.6.0", lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    if identity is not None:
        app.include_router(identity.router)
        app.include_router(companion.router)
        app.include_router(imagination.router)
        app.include_router(life.router)

    @app.get("/api/v1/planet")
    async def planet_dna():
        hub = app.state.hub
        if hub.world.planet is None:
            return JSONResponse({"detail": "planet_unavailable"}, status_code=404)
        return hub.world.planet.public() | {
            "operatingDomain": hub.world.infinite.bounds,
            "regionCap": hub.infinite.state.region_cap,
        }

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
            watcher = asyncio.create_task(watch_session(hub, peer))
            tasks.update((reader, writer, overload, watcher))
            finished, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            if reader in finished:
                code = reader.result()
            elif watcher in finished:
                code = watcher.result()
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
