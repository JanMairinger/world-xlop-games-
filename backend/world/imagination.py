"""Private, explicitly requested model turns and separately moderated public fiction."""
from __future__ import annotations

import asyncio
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import ipaddress
import json
import os
import re
import time
import unicodedata
import uuid

from fastapi import APIRouter, HTTPException, Request

from .identity import SafeIdentityRoute

CATEGORIES = frozenset({"rumour", "legend", "dream", "event"})
TOPICS = frozenset({"village", "lyria", "aethel", "krome"})
CIV_TOPICS = {"settlement_idea": "settlement", "object_idea": "object"}
DIALOGUE_LIMIT = 140
HISTORY_LIMIT = 5
RECENT_LIMIT = 12
MEMORY_LIMIT = 64
MEMORY_API_LIMIT = MEMORY_LIMIT
RECENT_THREADS = 128
RECENT_SECONDS = 20 * 60
MAX_JOBS = 24
QUEUE_SECONDS = 45  # A requested turn can wait behind one bounded inference.
JOB_SECONDS = 35
LORE_LIMIT = 256
REACTION_LIMIT = 256
SECRETS = re.compile(
    r"(?i)(?:\b[\w.%+\-]+@[\w.\-]+|\b[A-Z][A-Z0-9+.-]*://|"
    r"\b(?:token|secret|password|api[_-]?key)\s*[:=]|\bbearer\s+|"
    r"[A-Z0-9_\-]{32,})"
)
ADDRESSES = re.compile(r"[0-9a-fA-F.:]{2,}")


def safe_content(value: object, maximum: int) -> str:
    """Bound and normalize plain text; reject recognizable contacts and credentials.

    This is data minimization, not a detector for arbitrary personal information.
    Only explicitly submitted, opted-in dialogue is ever sent to the model.
    """
    if not isinstance(value, str) or len(value) > maximum or any(
        unicodedata.category(char).startswith("C") for char in value
    ):
        raise ValueError("invalid_text")
    cleaned = unicodedata.normalize("NFC", value.strip())
    if not 1 <= len(cleaned) <= maximum or SECRETS.search(cleaned):
        raise ValueError("invalid_text")
    for literal in ADDRESSES.findall(cleaned):
        # A leading/trailing sentence period is not part of an address.
        literal = literal.strip(".")
        if "." not in literal and ":" not in literal:
            continue
        try:
            ipaddress.ip_address(literal)
        except ValueError:
            continue
        raise ValueError("invalid_text")
    return cleaned


def _uuid(value: object) -> str:
    if not isinstance(value, str) or len(value) != 36:
        raise ValueError("invalid_id")
    return str(uuid.UUID(value))


def _required_id(value: object) -> str:
    try:
        return _uuid(value)
    except ValueError:
        raise HTTPException(422, "invalid_id") from None


def _configured(name: str) -> frozenset[str]:
    """Fail closed on an invalid provisioned allowlist. No login names or defaults."""
    value = os.getenv(name, "")
    if not value.strip():
        return frozenset()
    try:
        parts = value.split(",")
        if len(parts) > 16:
            raise ValueError
        return frozenset(_uuid(part.strip()) for part in parts)
    except ValueError:
        return frozenset()


def _single_config(name: str) -> str | None:
    result = _configured(name)
    return next(iter(result)) if len(result) == 1 else None


class ImaginationRoute(SafeIdentityRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def route(request: Request):
            response = await handler(request)
            response.headers["Cache-Control"] = "no-store"
            return response

        return route


@dataclass(frozen=True)
class Line:
    id: str
    role: str
    text: str
    at: datetime

    @classmethod
    def new(cls, role, text):
        return cls(str(uuid.uuid4()), role, text, datetime.now(timezone.utc))

    def public(self):
        return {"id": self.id, "role": self.role, "text": self.text, "at": self.at.isoformat()}


@dataclass
class Thread:
    updated: float
    lines: deque[Line] = field(default_factory=lambda: deque(maxlen=RECENT_LIMIT))


@dataclass
class Job:
    id: str
    mode: str
    profile_id: str
    actor_id: str
    world_id: str
    expires: float
    context: dict
    line: Line | None = None
    civilization_region: str | None = None


SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS xlop_imagination_consent (
        world_id uuid NOT NULL REFERENCES xlop_instance_identity(namespace_id),
        profile_id uuid NOT NULL REFERENCES xlop_profile(id) ON DELETE CASCADE,
        share boolean NOT NULL,
        remember boolean NOT NULL,
        CHECK (NOT remember OR share),
        PRIMARY KEY (world_id, profile_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS xlop_imagination_memory (
        id uuid PRIMARY KEY,
        world_id uuid NOT NULL REFERENCES xlop_instance_identity(namespace_id),
        profile_id uuid NOT NULL REFERENCES xlop_profile(id) ON DELETE CASCADE,
        actor_id uuid NOT NULL REFERENCES xlop_companion(id) ON DELETE CASCADE,
        role text NOT NULL CHECK (role IN ('human', 'ai')),
        body varchar(140) NOT NULL,
        at timestamptz NOT NULL,
        provenance text NOT NULL CHECK (provenance IN ('direct_address', 'local_model_reply')),
        event_version integer NOT NULL CHECK (event_version=1),
        source_id uuid NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS xlop_imagination_memory_owner_idx
        ON xlop_imagination_memory (world_id, profile_id, at DESC, id DESC)
    """,
    """
    CREATE TABLE IF NOT EXISTS xlop_imagination_lore (
        id uuid PRIMARY KEY,
        world_id uuid NOT NULL REFERENCES xlop_instance_identity(namespace_id),
        actor_id uuid NOT NULL REFERENCES xlop_companion(id),
        requested_by uuid NOT NULL REFERENCES xlop_profile(id),
        actor_name varchar(24) NOT NULL,
        category text NOT NULL CHECK (category IN ('rumour','legend','dream','event')),
        topic text NOT NULL CHECK (topic IN ('village','lyria','aethel','krome')),
        title varchar(60) NOT NULL,
        body varchar(360) NOT NULL,
        at timestamptz NOT NULL DEFAULT now(),
        provenance text NOT NULL CHECK (provenance='local_model_fiction'),
        event_version integer NOT NULL CHECK (event_version=1),
        status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected'))
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS xlop_imagination_lore_world_idx
        ON xlop_imagination_lore (world_id, at DESC, id DESC)
    """,
    """
    CREATE TABLE IF NOT EXISTS xlop_imagination_review (
        lore_id uuid PRIMARY KEY REFERENCES xlop_imagination_lore(id) ON DELETE CASCADE,
        world_id uuid NOT NULL REFERENCES xlop_instance_identity(namespace_id),
        reviewer_id uuid NOT NULL REFERENCES xlop_profile(id),
        decision text NOT NULL CHECK (decision IN ('approved','rejected')),
        at timestamptz NOT NULL DEFAULT now(),
        event_version integer NOT NULL CHECK (event_version=1)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS xlop_imagination_reaction (
        lore_id uuid NOT NULL REFERENCES xlop_imagination_lore(id) ON DELETE CASCADE,
        world_id uuid NOT NULL REFERENCES xlop_instance_identity(namespace_id),
        profile_id uuid NOT NULL REFERENCES xlop_profile(id) ON DELETE CASCADE,
        at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (lore_id, profile_id)
    )
    """,
)


class Imagination:
    def __init__(self, store, identity):
        self.store, self.identity = store, identity
        self.admins = _configured("XLOP_ADMIN_PROFILE_IDS")
        self.director = _single_config("XLOP_DIRECTOR_ACTOR_ID")
        self.mayor = _single_config("XLOP_MAYOR_ACTOR_ID")
        self.lock = asyncio.Lock()
        self.online: dict[str, dict] = {}
        self.civilization = None
        self.civilization_bridges: set[str] = set()
        self.wakes: dict[str, asyncio.Event] = {}
        self.outcomes: OrderedDict[tuple[str, str, str], tuple[str, float]] = OrderedDict()
        self.waiting: dict[tuple[str, str], Job] = {}
        self.inflight: dict[str, Job] = {}
        self.recent: OrderedDict[tuple[str, str, str], Thread] = OrderedDict()
        self.quota: OrderedDict[tuple[str, str, str], deque[float]] = OrderedDict()
        self.router = APIRouter(prefix="/api/v1/imagination", route_class=ImaginationRoute)
        self.router.add_api_route("/state", self.state, methods=["GET"])
        self.router.add_api_route("/state", self.change_state, methods=["PATCH"])
        self.router.add_api_route("/targets", self.targets, methods=["GET"])
        self.router.add_api_route("/dialogue", self.dialogue, methods=["GET"])
        self.router.add_api_route("/dialogue", self.address, methods=["POST"], status_code=202)
        self.router.add_api_route("/memory", self.memory, methods=["GET"])
        self.router.add_api_route("/memory", self.erase, methods=["DELETE"])
        self.router.add_api_route("/lore", self.lore, methods=["GET"])
        self.router.add_api_route("/lore", self.dream, methods=["POST"], status_code=202)
        self.router.add_api_route("/lore/{lore_id}/review", self.review, methods=["POST"])
        self.router.add_api_route("/lore/{lore_id}/react", self.react, methods=["POST"])

    async def initialize(self):
        async with await self.store.connect() as conn:
            for statement in SCHEMA:
                await conn.execute(statement)
            await conn.execute("""
                ALTER TABLE xlop_imagination_lore ADD COLUMN IF NOT EXISTS
                  source text NOT NULL DEFAULT 'requested' CHECK (source IN ('requested','autonomous'))
            """)

    async def _profile(self, request: Request, *, write=False):
        profile = await self.identity.require(request, write=write)
        if profile["worldId"] != self.identity.world_id:
            raise HTTPException(403, "wrong_world")
        return profile

    @staticmethod
    async def _body(request: Request):
        def unique(pairs):
            obj = {}
            for key, value in pairs:
                if key in obj:
                    raise ValueError
                obj[key] = value
            return obj

        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            raise HTTPException(415, "json_required")
        data = bytearray()
        try:
            async for chunk in request.stream():
                if len(data) + len(chunk) > 2048:
                    raise HTTPException(413, "body_too_large")
                data.extend(chunk)
            obj = json.loads(data.decode("utf-8"), object_pairs_hook=unique)
        except (ValueError, RecursionError):
            raise HTTPException(422, "invalid_request") from None
        if not isinstance(obj, dict):
            raise HTTPException(422, "invalid_request")
        return obj

    @staticmethod
    async def _one(conn, statement, params):
        return await (await conn.execute(statement, params)).fetchone()

    @staticmethod
    async def _all(conn, statement, params):
        return await (await conn.execute(statement, params)).fetchall()

    async def _consent(self, conn, world_id, profile_id):
        row = await self._one(conn, """
            SELECT share, remember FROM xlop_imagination_consent
            WHERE world_id=%s AND profile_id=%s
        """, (world_id, profile_id))
        return row or (False, False)

    def _public_state(self, profile_id, share, remember):
        return {"share": share, "remember": remember, "canReview": profile_id in self.admins,
                **({"civilizationIdeas": True} if self.civilization is not None else {})}

    async def state(self, request: Request):
        profile = await self._profile(request)
        async with await self.store.connect() as conn:
            share, remember = await self._consent(conn, profile["worldId"], profile["id"])
        return self._public_state(profile["id"], share, remember)

    def _forget_dialogue(self, world_id, profile_id):
        for key in list(self.recent):
            if key[:2] == (world_id, profile_id):
                del self.recent[key]
        for key in list(self.outcomes):
            if key[:2] == (world_id, profile_id):
                del self.outcomes[key]
        for table in (self.waiting, self.inflight):
            for key, job in list(table.items()):
                if (job.world_id, job.profile_id) == (world_id, profile_id) and job.mode == "dialogue":
                    del table[key]

    async def change_state(self, request: Request):
        p = await self._profile(request, write=True)
        body = await self._body(request)
        if not body or body.keys() - {"share", "remember"} or any(type(v) is not bool for v in body.values()):
            raise HTTPException(422, "invalid_consent")
        world_id, profile_id = p["worldId"], p["id"]
        async with self.lock:
            async with await self.store.connect() as conn:
                share, remember = await self._consent(conn, world_id, profile_id)
                next_share = body.get("share", share)
                if body.get("remember") is True and not next_share:
                    raise HTTPException(422, "sharing_required")
                next_remember = next_share and body.get("remember", remember)
                await conn.execute("""
                    INSERT INTO xlop_imagination_consent (world_id,profile_id,share,remember)
                    VALUES (%s,%s,%s,%s)
                    ON CONFLICT (world_id,profile_id) DO UPDATE SET share=EXCLUDED.share,remember=EXCLUDED.remember
                """, (world_id, profile_id, next_share, next_remember))
                if not next_remember:
                    await self._delete_memory(conn, world_id, profile_id)
            if not next_share or (remember and not next_remember):
                self._forget_dialogue(world_id, profile_id)
        return self._public_state(profile_id, next_share, next_remember)

    async def _delete_memory(self, conn, world_id, profile_id):
        await conn.execute("""
            DELETE FROM xlop_imagination_memory WHERE world_id=%s AND profile_id=%s
        """, (world_id, profile_id))

    async def erase(self, request: Request):
        p = await self._profile(request, write=True)
        world_id, profile_id = p["worldId"], p["id"]
        async with self.lock:
            async with await self.store.connect() as conn:
                await self._delete_memory(conn, world_id, profile_id)
            self._forget_dialogue(world_id, profile_id)
        return {"entries": []}

    async def memory(self, request: Request):
        p = await self._profile(request)
        async with self.lock:
            async with await self.store.connect() as conn:
                rows = await self._all(conn, """
                    SELECT id,actor_id,role,body,at,provenance,source_id FROM xlop_imagination_memory
                    WHERE world_id=%s AND profile_id=%s ORDER BY at DESC,id DESC LIMIT %s
                """, (p["worldId"], p["id"], MEMORY_API_LIMIT))
        return {"entries": [
            {"id": str(r[0]), "actorId": str(r[1]), "role": r[2], "text": r[3],
             "at": r[4].isoformat(), "provenance": r[5], "sourceId": str(r[6]),
             "worldId": p["worldId"], "version": 1}
            for r in rows
        ]}

    def _role(self, actor_id, owner_id):
        if owner_id in self.admins:
            if actor_id == self.mayor:
                return "mayor"
            if actor_id == self.director:
                return "director"
        return "companion"

    async def connected(self, actor, wake=None, *, civilization_ideas=False):
        if actor.get("kind") != "ai" or actor.get("worldId") != self.identity.world_id:
            return
        async with self.lock:
            self.online[actor["id"]] = dict(actor)
            if civilization_ideas:
                self.civilization_bridges.add(actor["id"])
            else:
                self.civilization_bridges.discard(actor["id"])
            if wake is not None:
                self.wakes[actor["id"]] = wake

    def _notify(self, actor_id):
        wake = self.wakes.get(actor_id)
        if wake is not None:
            wake.set()

    @staticmethod
    def _job_key(job):
        return job.world_id, job.profile_id, job.actor_id

    def _outcome(self, job, code):
        if job is not None and job.mode == "dialogue":
            key = self._job_key(job)
            self.outcomes[key] = (code, time.monotonic() + RECENT_SECONDS)
            self.outcomes.move_to_end(key)
            if len(self.outcomes) > RECENT_THREADS:
                self.outcomes.popitem(last=False)

    async def disconnected(self, actor):
        async with self.lock:
            actor_id = actor["id"]
            self.online.pop(actor_id, None)
            self.civilization_bridges.discard(actor_id)
            self.wakes.pop(actor_id, None)
            self._outcome(self.inflight.pop(actor_id, None), "offline")
            for mode in ("dialogue", "lore"):
                self._outcome(self.waiting.pop((actor_id, mode), None), "offline")

    async def targets(self, request: Request):
        p = await self._profile(request)
        world = p["worldId"]
        async with await self.store.connect() as conn:
            own = await self._one(conn, """
                SELECT id,name FROM xlop_companion WHERE world_id=%s AND owner_id=%s
            """, (world, p["id"]))
        async with self.lock:
            actors = [
                {"id": a["id"], "name": a["name"], "role": self._role(a["id"], a["ownerId"]),
                 "ready": True, "owned": a["ownerId"] == p["id"]}
                for a in self.online.values() if a["worldId"] == world
            ]
        if own and all(a["id"] != str(own[0]) for a in actors):
            actors.append({"id": str(own[0]), "name": own[1], "role": self._role(str(own[0]), p["id"]),
                           "ready": False, "owned": True})
        return {"actors": sorted(actors, key=lambda a: (not a["owned"], a["name"].casefold(), a["id"]))}

    def _prune(self, now):
        for key, job in list(self.waiting.items()):
            if job.expires <= now:
                del self.waiting[key]
                self._outcome(job, "timeout")
        for key, job in list(self.inflight.items()):
            if job.expires <= now:
                del self.inflight[key]
                self._outcome(job, "timeout")
        for key, (_, deadline) in list(self.outcomes.items()):
            if deadline <= now:
                del self.outcomes[key]
        for key, thread in list(self.recent.items()):
            if thread.updated + RECENT_SECONDS <= now:
                del self.recent[key]

    def _charge(self, world, principal, action, count, seconds, now):
        key = (world, principal, action)
        window = self.quota.setdefault(key, deque(maxlen=count))
        self.quota.move_to_end(key)
        if len(self.quota) > 4096:
            self.quota.popitem(last=False)
        while window and window[0] <= now - seconds:
            window.popleft()
        if len(window) >= count:
            raise HTTPException(429, "turn_rate_limit")
        window.append(now)

    def _target(self, world, actor_id):
        target = self.online.get(actor_id)
        if not target or target["worldId"] != world:
            raise HTTPException(409, "actor_not_ready")
        return target

    def _slot(self, actor_id, mode):
        current = self.inflight.get(actor_id)
        if (actor_id, mode) in self.waiting or (current and current.mode == mode):
            raise HTTPException(409, "actor_busy")
        if len(self.waiting) + len(self.inflight) >= MAX_JOBS:
            raise HTTPException(429, "world_queue_full")

    def _recent_add(self, job, line, now):
        key = (job.world_id, job.profile_id, job.actor_id)
        thread = self.recent.setdefault(key, Thread(now))
        self.recent.move_to_end(key)
        if len(self.recent) > RECENT_THREADS:
            self.recent.popitem(last=False)
        thread.updated = now
        thread.lines.append(line)

    async def _history(self, conn, world, profile, actor):
        stored = await self._all(conn, """
            SELECT id,role,body,at FROM xlop_imagination_memory
            WHERE world_id=%s AND profile_id=%s AND actor_id=%s
            ORDER BY at DESC,id DESC LIMIT %s
        """, (world, profile, actor, RECENT_LIMIT))
        live = self.recent.get((world, profile, actor))
        by_id = {str(r[0]): Line(str(r[0]), r[1], r[2], r[3]) for r in stored}
        if live:
            by_id.update({line.id: line for line in live.lines})
        return sorted(by_id.values(), key=lambda line: (line.at, line.id))[-RECENT_LIMIT:]

    async def dialogue(self, request: Request, actorId: str = ""):
        p = await self._profile(request)
        actor_id, world, profile = _required_id(actorId), p["worldId"], p["id"]
        async with self.lock:
            self._prune(time.monotonic())
            async with await self.store.connect() as conn:
                allowed, _ = await self._consent(conn, world, profile)
                lines = await self._history(conn, world, profile, actor_id) if allowed else []
            current = (self.waiting.get((actor_id, "dialogue")), self.inflight.get(actor_id))
            pending = any(job and job.mode == "dialogue" and (job.world_id, job.profile_id) == (world, profile)
                          for job in current)
            outcome = self.outcomes.get((world, profile, actor_id)) if allowed and not pending else None
        return {"messages": [line.public() for line in lines], "pending": pending, **(
            {"outcome": outcome[0]} if outcome else {})}

    async def address(self, request: Request):
        p = await self._profile(request, write=True)
        body = await self._body(request)
        if body.keys() != {"actorId", "text"}:
            raise HTTPException(422, "invalid_request")
        actor_id = _required_id(body["actorId"])
        try:
            text = safe_content(body["text"], DIALOGUE_LIMIT)
        except ValueError:
            raise HTTPException(422, "unsafe_dialogue") from None
        world, profile = p["worldId"], p["id"]
        async with self.lock:
            now = time.monotonic()
            self._prune(now)
            self._target(world, actor_id)
            async with await self.store.connect() as conn:
                allowed, _ = await self._consent(conn, world, profile)
            if not allowed:
                raise HTTPException(403, "sharing_required")
            self._slot(actor_id, "dialogue")
            previous = self.recent.get((world, profile, actor_id))
            if previous:
                last_human = next((line for line in reversed(previous.lines) if line.role == "human"), None)
                if (last_human and last_human.text == text
                    and (datetime.now(timezone.utc) - last_human.at).total_seconds() < 12):
                    raise HTTPException(409, "duplicate_address")
            self._charge(world, profile, "dialogue", 1, 2, now)
            self._charge(world, profile, "dialogue_minute", 6, 60, now)
            line = Line.new("human", text)
            job = Job(str(uuid.uuid4()), "dialogue", profile, actor_id, world, now + QUEUE_SECONDS, {}, line)
            self.waiting[actor_id, "dialogue"] = job
            self._recent_add(job, line, now)
            self.outcomes.pop(self._job_key(job), None)
            self._notify(actor_id)
        return {"id": job.id, "pending": True}

    async def dream(self, request: Request):
        p = await self._profile(request, write=True)
        body = await self._body(request)
        if (body.keys() != {"actorId", "category", "topic"}
            or not isinstance(body["category"], str) or body["category"] not in CATEGORIES
            or not isinstance(body["topic"], str) or body["topic"] not in TOPICS | CIV_TOPICS.keys()):
            raise HTTPException(422, "invalid_lore_request")
        actor_id = _required_id(body["actorId"])
        world, profile = p["worldId"], p["id"]
        idea = CIV_TOPICS.get(body["topic"])
        context = {"category": body["category"], "topic": body["topic"]}
        async with self.lock:
            now = time.monotonic()
            self._prune(now)
            actor = self._target(world, actor_id)
            if (actor["ownerId"] != profile and
                not (profile in self.admins and self._role(actor_id, actor["ownerId"]) in {"director", "mayor"})):
                raise HTTPException(403, "lore_actor_forbidden")
            self._slot(actor_id, "lore")
            region_id = None
            if idea:
                if context["category"] != "dream":
                    raise HTTPException(422, "invalid_lore_request")
                if self.civilization is None:
                    raise HTTPException(404, "civilization_not_available")
                if actor_id not in self.civilization_bridges:
                    raise HTTPException(409, "civilization_bridge_required")
                site = await self.civilization.idea_site(world, profile)
                if site is None:
                    raise HTTPException(409, "civilization_settlement_required")
                region_id, biome, scale = site
                context = {"category": "dream", "topic": "village",
                           "civilization": {"kind": idea, "biome": biome, "scale": scale}}
            async with await self.store.connect() as conn:
                total, daily = await self._one(conn, """
                    SELECT COUNT(*), COUNT(*) FILTER (WHERE requested_by=%s AND at > now()-interval '1 day')
                    FROM xlop_imagination_lore WHERE world_id=%s
                """, (profile, world))
            if total >= LORE_LIMIT:
                raise HTTPException(429, "world_book_full")
            if daily >= 12:
                raise HTTPException(429, "daily_lore_limit")
            self._charge(world, profile, "lore", 1, 30, now)
            self._charge(world, "", "lore_world", 12, 60, now)
            job = Job(str(uuid.uuid4()), "lore", profile, actor_id, world, now + QUEUE_SECONDS,
                      context, civilization_region=region_id)
            self.waiting[actor_id, "lore"] = job
            self._notify(actor_id)
        return {"id": job.id, "pending": True}

    async def next_job(self, actor):
        async with self.lock:
            now = time.monotonic()
            self._prune(now)
            actor_id = actor["id"]
            online = self.online.get(actor_id)
            if (not online or online["worldId"] != actor["worldId"] or actor_id in self.inflight):
                return None
            self.online[actor_id] = dict(actor)
            for mode in ("dialogue", "lore"):
                job = self.waiting.pop((actor_id, mode), None)
                if job is None:
                    continue
                if mode == "dialogue":
                    async with await self.store.connect() as conn:
                        allowed, _ = await self._consent(conn, job.world_id, job.profile_id)
                        if not allowed:
                            continue
                        lines = await self._history(conn, job.world_id, job.profile_id, actor_id)
                    # Ensure last message is the explicit request. An accepted author
                    # can address a different actor concurrently but not this one.
                    lines = [line for line in lines if line.id != job.line.id] + [job.line]
                    job.context = {"history": [{"role": line.role, "text": line.text} for line in lines[-HISTORY_LIMIT:]]}
                job.expires = time.monotonic() + JOB_SECONDS
                self.inflight[actor_id] = job
                return job
        return None

    def _current(self, actor, job):
        return (
            self.inflight.get(actor["id"]) is job and actor["id"] in self.online
            and actor["worldId"] == job.world_id and job.expires > time.monotonic()
        )

    async def send_job(self, actor, job, send):
        # A successful revoke waits for any already-started write and defeats any
        # pending write. It can't undo data previously seen by a remote model.
        async with self.lock:
            if not self._current(actor, job):
                return False
            await send()
            return True

    async def drop_job(self, actor, job, reason="timeout"):
        async with self.lock:
            if self.inflight.get(actor["id"]) is job:
                del self.inflight[actor["id"]]
                self._outcome(job, reason)

    async def send_autonomous(self, actor, send):
        # Linearize against a newly queued private request. In-flight model
        # work is bounded and may finish, but no new autonomous turn jumps it.
        async with self.lock:
            actor_id = actor["id"]
            self._prune(time.monotonic())
            if (actor_id not in self.online or (actor_id, "dialogue") in self.waiting
                    or (actor_id, "lore") in self.waiting or actor_id in self.inflight):
                return False
            await send()
            return True

    async def record_autonomous(self, actor, job, proposal, on_insert):
        async with self.lock:
            if actor["id"] not in self.online:
                return "rejected"
            return await self._record(actor, job, proposal["title"], proposal["text"],
                                      on_insert=on_insert)

    async def finish_job(self, actor, job, action, *, mind_effect=None):
        async with self.lock:
            if not self._current(actor, job):
                return "rejected"
            del self.inflight[actor["id"]]
            if action == {"type": "idle"}:
                self._outcome(job, "timeout")
                return "idle"
            if not isinstance(action, dict):
                return "rejected"
            try:
                if job.mode == "dialogue" and action.keys() == {"type", "text"} and action["type"] == "chat":
                    return await self._reply(job, safe_content(action["text"], DIALOGUE_LIMIT), mind_effect=mind_effect)
                if (job.mode == "lore" and action.keys() == {"type", "category", "title", "text"}
                    and action["type"] == "lore" and action["category"] == job.context["category"]):
                    return await self._record(actor, job, safe_content(action["title"], 60),
                                              safe_content(action["text"], 360), mind_effect=mind_effect)
            except ValueError:
                self._outcome(job, "timeout")
                return "rejected"
            self._outcome(job, "timeout")
            return "rejected"

    async def _reply(self, job, text, *, mind_effect=None):
        reply = Line.new("ai", text)
        async with await self.store.connect() as conn:
            share, remember = await self._consent(conn, job.world_id, job.profile_id)
            if not share:
                return "rejected"
            if remember:
                for line, provenance in ((job.line, "direct_address"), (reply, "local_model_reply")):
                    await conn.execute("""
                        INSERT INTO xlop_imagination_memory
                          (id,world_id,profile_id,actor_id,role,body,at,provenance,event_version,source_id)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,1,%s) ON CONFLICT (id) DO NOTHING
                    """, (line.id, job.world_id, job.profile_id, job.actor_id,
                          line.role, line.text, line.at, provenance, job.id))
                await conn.execute("""
                    DELETE FROM xlop_imagination_memory
                    WHERE world_id=%s AND profile_id=%s AND id IN (
                        SELECT id FROM xlop_imagination_memory WHERE world_id=%s AND profile_id=%s
                        ORDER BY at DESC,id DESC OFFSET %s
                    )
                """, (job.world_id, job.profile_id, job.world_id, job.profile_id, MEMORY_LIMIT))
            if mind_effect:
                await mind_effect(conn, job, "dialogue")
        self._recent_add(job, reply, time.monotonic())
        return "applied"

    async def _record(self, actor, job, title, text, *, on_insert=None, mind_effect=None):
        try:
            actor_name = safe_content(actor["name"], 24)
        except ValueError:
            actor_name = "AI"
        async with await self.store.connect() as conn:
            count, daily = await self._one(conn, """
                SELECT COUNT(*), COUNT(*) FILTER (WHERE requested_by=%s AND at > now()-interval '1 day')
                FROM xlop_imagination_lore WHERE world_id=%s
            """, (job.profile_id, job.world_id))
            if count >= LORE_LIMIT or daily >= 12:
                return "rejected"
            row = await self._one(conn, """
                INSERT INTO xlop_imagination_lore
                    (id,world_id,actor_id,requested_by,actor_name,category,topic,title,body,provenance,event_version,source)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'local_model_fiction',1,%s)
                ON CONFLICT (id) DO NOTHING RETURNING id
            """, (job.id, job.world_id, job.actor_id, job.profile_id, actor_name,
                  job.context["category"], job.context["topic"], title, text,
                  "autonomous" if on_insert else "requested"))
            if row and job.civilization_region is not None:
                await conn.execute("""
                    INSERT INTO xlop_civ_idea (lore_id, world_id, region_id, kind)
                    VALUES (%s,%s,%s,%s)
                """, (job.id, job.world_id, job.civilization_region, job.context["civilization"]["kind"]))
            if row and on_insert:
                await on_insert(conn)
            if row and mind_effect:
                await mind_effect(conn, job, "legend")
        return "applied" if row else "rejected"

    async def lore(self, request: Request):
        self.identity.check_origin(request)
        token = request.cookies.get(self.identity.cookie_name)
        p = await self.identity.resolve(token) if token else None
        p_id = p["id"] if p and p["worldId"] == self.identity.world_id else None
        world = self.identity.world_id
        async with await self.store.connect() as conn:
            rows = await self._all(conn, """
                SELECT l.id,l.actor_id,l.actor_name,l.category,l.title,l.body,l.status,l.at,l.topic,
                       (SELECT COUNT(*) FROM xlop_imagination_reaction r WHERE r.world_id=l.world_id AND r.lore_id=l.id),
                       l.provenance, l.event_version, l.source
                FROM xlop_imagination_lore l WHERE l.world_id=%s
                  AND (l.status != 'rejected' OR %s OR l.requested_by=%s)
                ORDER BY CASE l.status WHEN 'pending' THEN 0 WHEN 'approved' THEN 1 ELSE 2 END,
                         l.at DESC,l.id DESC LIMIT %s
            """, (world, p_id in self.admins, p_id, LORE_LIMIT))
            ideas = {}
            if self.civilization is not None and rows:
                details = await self._all(conn, """
                    SELECT lore_id, region_id, kind FROM xlop_civ_idea
                    WHERE world_id=%s AND lore_id=ANY(%s)
                """, (world, [r[0] for r in rows]))
                ideas = {r[0]: {"regionId": r[1], "kind": r[2]} for r in details}
        return {"entries": [
            {"id": str(r[0]), "actorId": str(r[1]), "actorName": r[2], "category": r[3], "title": r[4],
             "text": r[5], "status": r[6], "at": r[7].isoformat(), "topic": r[8], "reactions": r[9],
             "provenance": r[10], "version": r[11], "worldId": world, "source": r[12],
             **({"civilization": ideas[r[0]]} if r[0] in ideas else {})}
            for r in rows
        ]}

    async def review(self, request: Request, lore_id: str):
        p = await self._profile(request, write=True)
        if p["id"] not in self.admins:
            raise HTTPException(403, "review_forbidden")
        lore_id = _required_id(lore_id)
        body = await self._body(request)
        if body.keys() != {"decision"} or body["decision"] not in ("approved", "rejected"):
            raise HTTPException(422, "invalid_review")
        decision = body["decision"]
        world = p["worldId"]
        async with self.lock:
            async with await self.store.connect() as conn:
                row = await self._one(conn, """
                    SELECT status FROM xlop_imagination_lore WHERE world_id=%s AND id=%s FOR UPDATE
                """, (world, lore_id))
                if not row:
                    raise HTTPException(404, "lore_not_found")
                previous, = row
                if previous != "pending" and previous != decision:
                    raise HTTPException(409, "review_final")
                if previous == "pending":
                    await conn.execute("UPDATE xlop_imagination_lore SET status=%s WHERE world_id=%s AND id=%s",
                                       (decision, world, lore_id))
                    await conn.execute("""
                        INSERT INTO xlop_imagination_review (lore_id,world_id,reviewer_id,decision,event_version)
                        VALUES (%s,%s,%s,%s,1)
                    """, (lore_id, world, p["id"], decision))
        return {"id": lore_id, "status": decision}

    async def react(self, request: Request, lore_id: str):
        p = await self._profile(request, write=True)
        lore_id = _required_id(lore_id)
        body = await self._body(request)
        if body:
            raise HTTPException(422, "invalid_reaction")
        world = p["worldId"]
        async with self.lock:
            async with await self.store.connect() as conn:
                row = await self._one(conn, """
                    SELECT 1 FROM xlop_imagination_lore WHERE world_id=%s AND id=%s AND status!='rejected' FOR UPDATE
                """, (world, lore_id))
                if not row:
                    raise HTTPException(404, "lore_not_found")
                count, = await self._one(conn, """
                    SELECT COUNT(*) FROM xlop_imagination_reaction WHERE world_id=%s AND lore_id=%s
                """, (world, lore_id))
                if count < REACTION_LIMIT:
                    inserted = await self._one(conn, """
                        INSERT INTO xlop_imagination_reaction (lore_id,world_id,profile_id) VALUES (%s,%s,%s)
                        ON CONFLICT (lore_id,profile_id) DO NOTHING RETURNING profile_id
                    """, (lore_id, world, p["id"]))
                    count += bool(inserted)
        return {"id": lore_id, "reactions": count}
