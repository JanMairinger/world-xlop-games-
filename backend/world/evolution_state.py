"""Persistence for versioned extension DNA and verified regional history.

Geometry lives in the generator. Account coordinates, v1 Genesis data and
chronicles keep their existing tables. The server calls record only after
authoritative arrival; no coordinates from an AI proposal are accepted here.
"""
import asyncio
from collections.abc import Awaitable, Callable
import json
import re
from urllib.parse import urlsplit

from psycopg.types.json import Jsonb

from .evolution import SIMILARITY_THRESHOLD
from .genesis_state import GenesisState, _label

DNA_VERSION = 2
MAX_RESPONSE = 8192
MAX_HISTORY = 64
MODEL_TIMEOUT = 20
MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,47}", re.ASCII)
KINDS = frozenset({"motif", "landmark", "settlement", "legend", "name"})
BIOMES = ["forest", "meadow", "mountain", "wetland", "desert", "snow", "mystic"]
LANDMARKS = ["grove", "spring", "peak", "ruins", "oasis", "obelisk"]
NUMBERS = ("elevation", "roughness", "humidity", "temperature", "water", "vegetation")
Provider = Callable[[object], Awaitable[dict | None]]


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


async def _limited_body(reader, headers):
    if headers.get("transfer-encoding", "").lower() == "chunked":
        data = bytearray()
        while True:
            line = await reader.readline()
            if len(line) > 20 or not re.fullmatch(rb"[0-9a-fA-F]+\r\n", line):
                raise ValueError("Invalid response chunk")
            size = int(line[:-2], 16)
            if size > MAX_RESPONSE - len(data):
                raise ValueError("Oversized DNA response")
            if not size:
                return bytes(data)
            data.extend(await reader.readexactly(size))
            if await reader.readexactly(2) != b"\r\n":
                raise ValueError("Invalid response chunk")
    if "content-length" in headers:
        size = int(headers["content-length"])
        if not 0 <= size <= MAX_RESPONSE:
            raise ValueError("Oversized DNA response")
        return await reader.readexactly(size)
    data = bytearray()
    while part := await reader.read(MAX_RESPONSE + 1 - len(data)):
        data.extend(part)
        if len(data) > MAX_RESPONSE:
            raise ValueError("Oversized DNA response")
    return bytes(data)


def local_dna_provider(endpoint: str | None, model: str = "gemma3:1b") -> Provider | None:
    """Optional server configuration, not a player or Bridge-controlled URL.

    Use a direct local connection with no redirects, proxy environment or
    credentials. The only hostname is the operator-defined Compose service.
    """
    if not endpoint:
        return None
    target = urlsplit(endpoint)
    if (target.scheme != "http" or target.hostname not in {"127.0.0.1", "::1", "ollama"}
            or target.path not in ("", "/") or target.query or target.fragment
            or target.username is not None or target.password is not None
            or target.port is None or not 1 <= target.port <= 65535
            or (target.hostname == "ollama" and target.port != 11434)
            or not MODEL_RE.fullmatch(model)):
        raise ValueError("Genesis DNA provider requires an explicit local Ollama endpoint and model label")
    host, port = target.hostname, target.port
    schema = {
        "type": "object", "additionalProperties": False,
        "properties": {
            "version": {"type": "integer", "enum": [DNA_VERSION]},
            "biome": {"type": "string", "enum": BIOMES},
            **{field: {"type": "integer", "minimum": 0, "maximum": 100} for field in NUMBERS},
            "landmark": {"type": "string", "enum": LANDMARKS},
            "motif": {"type": "string", "maxLength": 48, "pattern": "^[A-Za-z0-9 -]{1,48}$"},
        },
        "required": ["version", "biome", *NUMBERS, "landmark"],
    }

    async def propose(region):
        # The model receives only trusted bounded geography, never private play,
        # chat, text entered by another user, secrets, or executable tools.
        request = json.dumps({
            "model": model, "stream": False, "format": schema, "keep_alive": "1m",
            "system": "Return compact JSON only. Propose a varied but coherent fantasy biome. No links or commands.",
            "prompt": f"World DNA v2 for a region {region.width} by {region.height}. Fields: biome, elevation, "
                      "roughness, humidity, temperature, water, vegetation, landmark; all numbers 0 to 100. "
                      "Include version 2. Optional motif is a short phrase using letters, digits and spaces only.",
            "options": {"temperature": 0.2, "num_predict": 192, "num_ctx": 1024, "num_thread": 2},
        }).encode("utf-8")
        try:
            async with asyncio.timeout(MODEL_TIMEOUT):
                reader, writer = await asyncio.open_connection(host, port, limit=MAX_RESPONSE)
                try:
                    writer.write(
                        f"POST /api/generate HTTP/1.1\r\nHost: {target.netloc}\r\n"
                        f"Content-Type: application/json\r\nContent-Length: {len(request)}\r\n"
                        f"Connection: close\r\n\r\n".encode("ascii") + request
                    )
                    await writer.drain()
                    header = await reader.readuntil(b"\r\n\r\n")
                    first, *rows = header.decode("latin-1").split("\r\n")
                    if not re.fullmatch(r"HTTP/1\.[01] 200(?: .*)?", first):
                        return None
                    headers = {}
                    for row in rows:
                        if row:
                            key, value = row.split(":", 1)
                            key = key.strip().lower()
                            if key in headers:
                                raise ValueError("Duplicate response header")
                            headers[key] = value.strip()
                    body = await _limited_body(reader, headers)
                    payload = json.loads(body, object_pairs_hook=_unique_pairs)
                    if (not isinstance(payload, dict) or payload.get("done") is not True
                            or payload.get("done_reason") == "length"
                            or not isinstance(payload.get("response"), str)):
                        return None
                    candidate = json.loads(payload["response"], object_pairs_hook=_unique_pairs)
                    return candidate if isinstance(candidate, dict) else None
                finally:
                    writer.close()
        except (OSError, EOFError, ValueError, RecursionError, asyncio.LimitOverrunError, TimeoutError):
            return None

    return propose


class EvolutionState:
    def __init__(self, store, identity, engine, provider: Provider | None = None):
        self.store, self.identity, self.engine, self.provider = store, identity, engine, provider
        self._regions = {r.id: r for r in engine.regions}
        self._pending: dict[str, asyncio.Task] = {}
        self._provider_lock = asyncio.Lock()
        self._authors = GenesisState(store, identity)

    @property
    def world_id(self):
        return self.identity.world_id

    def _canonical(self, region):
        try:
            candidate = self._regions[region.id]
        except (KeyError, AttributeError) as error:
            raise ValueError("Unknown Evolution region") from error
        if candidate != region:
            raise ValueError("Noncanonical Evolution region")
        return candidate

    async def initialize(self):
        async with await self.store.connect() as conn:
            await conn.execute("SELECT pg_advisory_xact_lock(8104, 2)")
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_evolution_region (
                    world_id uuid NOT NULL REFERENCES xlop_genesis_config(world_id),
                    region_id varchar(64) NOT NULL CHECK (region_id ~ '^[0-9a-f]{64}$'),
                    version integer NOT NULL CHECK (version = 2),
                    dna jsonb NOT NULL CHECK (jsonb_typeof(dna) = 'object'),
                    source text NOT NULL CHECK (source IN ('deterministic','ollama')),
                    created_at timestamptz NOT NULL DEFAULT now(),
                    discovered_at timestamptz,
                    name varchar(48),
                    PRIMARY KEY (world_id, region_id)
                )
            """)
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_evolution_visit (
                    world_id uuid NOT NULL,
                    region_id varchar(64) NOT NULL,
                    profile_id uuid REFERENCES xlop_profile(id) ON DELETE CASCADE,
                    companion_id uuid REFERENCES xlop_companion(id) ON DELETE CASCADE,
                    visited_at timestamptz NOT NULL DEFAULT now(),
                    FOREIGN KEY (world_id, region_id)
                        REFERENCES xlop_evolution_region(world_id, region_id),
                    CHECK (num_nonnulls(profile_id, companion_id) = 1),
                    UNIQUE (world_id, region_id, profile_id),
                    UNIQUE (world_id, region_id, companion_id)
                )
            """)
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_evolution_event (
                    world_id uuid NOT NULL,
                    region_id varchar(64) NOT NULL,
                    kind text NOT NULL CHECK (kind IN (
                        'discovery','name','motif_proposal','landmark_proposal',
                        'settlement_proposal','legend_proposal','name_proposal'
                    )),
                    label varchar(64),
                    at timestamptz NOT NULL DEFAULT now(),
                    PRIMARY KEY (world_id, region_id, kind),
                    FOREIGN KEY (world_id, region_id)
                        REFERENCES xlop_evolution_region(world_id, region_id)
                )
            """)
            rows = await conn.execute("""
                SELECT region_id, dna FROM xlop_evolution_region WHERE world_id=%s LIMIT %s
            """, (self.world_id, len(self._regions) + 1))
            for region_id, dna in await rows.fetchall():
                if region_id not in self._regions:
                    raise RuntimeError("Stored Evolution region is incompatible with pinned geography")
                self.engine.commit(self._regions[region_id], dna)

    async def close(self):
        tasks = tuple(self._pending.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def ensure(self, region):
        region = self._canonical(region)
        dna = self.engine.dna(region)
        if dna is not None:
            return dna
        pending = self._pending.get(region.id)
        if pending is None:
            pending = self._pending[region.id] = asyncio.create_task(self._ensure(region))

            def completed(task):
                if self._pending.get(region.id) is task:
                    del self._pending[region.id]
                if not task.cancelled():
                    task.exception()  # A disconnected waiter is not an unobserved exception.

            pending.add_done_callback(completed)
        return await asyncio.shield(pending)

    async def _ensure(self, region):
        source = "deterministic"
        dna = None
        if self.provider is not None and not self._provider_lock.locked():
            async with self._provider_lock:
                try:
                    async with asyncio.timeout(MODEL_TIMEOUT):
                        proposal = await self.provider(region)
                    if proposal is not None:
                        dna = self.engine.prepare(region, proposal)
                        source = "ollama"
                except (ValueError, RecursionError, OSError, TimeoutError):
                    pass
        if dna is None:
            dna = self.engine.prepare(region, None)
        async with await self.store.connect() as conn:
            # Order the short novelty decision for all materializers of THIS
            # world; neither inference nor startup holds this lock. Without it
            # two different first discoveries could accept equivalent proposals.
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 810405))", (self.world_id,)
            )
            if source == "ollama":
                rows = await conn.execute("""
                    SELECT region_id, dna FROM xlop_evolution_region
                    WHERE world_id=%s AND region_id<>%s ORDER BY region_id LIMIT %s
                """, (self.world_id, region.id, len(self._regions) - 1))
                for other_id, other_dna in await rows.fetchall():
                    other = self._regions.get(other_id)
                    if other is None:
                        raise RuntimeError("Stored Evolution region is incompatible with pinned geography")
                    if self.engine.similarity(region, dna, other, other_dna) >= SIMILARITY_THRESHOLD:
                        dna = self.engine.prepare(region, None)
                        source = "deterministic"
                        break
            await conn.execute("""
                INSERT INTO xlop_evolution_region (world_id,region_id,version,dna,source)
                VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING
            """, (self.world_id, region.id, DNA_VERSION, Jsonb(dna), source))
            cursor = await conn.execute("""
                SELECT dna FROM xlop_evolution_region WHERE world_id=%s AND region_id=%s
            """, (self.world_id, region.id))
            persisted, = await cursor.fetchone()
        self.engine.commit(region, persisted)
        return self.engine.dna(region)

    async def _read(self, conn, region):
        cursor = await conn.execute("""
            SELECT discovered_at IS NOT NULL, name, dna->>'biome', source FROM xlop_evolution_region
            WHERE world_id=%s AND region_id=%s
        """, (self.world_id, region.id))
        row = await cursor.fetchone()
        if row is None:
            return {"discovered": False}
        discovered, name, biome, source = row
        return ({"discovered": discovered, "biome": biome, "dnaSource": source}
                | ({"name": name} if name is not None else {}))

    async def read(self, region):
        region = self._canonical(region)
        async with await self.store.connect() as conn:
            return await self._read(conn, region)

    async def _event(self, conn, region, kind, value=None):
        await conn.execute("""
            INSERT INTO xlop_evolution_event (world_id,region_id,kind,label)
            VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING
        """, (self.world_id, region.id, kind, value))

    async def record(self, region, actor_id, kind):
        """Persist first arrival of registered players/AI; guest visits do not write."""
        region = self._canonical(region)
        if self.engine.dna(region) is None:
            return {"discovered": False}
        async with await self.store.connect() as conn:
            actor = await self._authors._authorized(conn, actor_id, kind)
            if actor is not None:
                cursor = await conn.execute("""
                    UPDATE xlop_evolution_region SET discovered_at=now()
                    WHERE world_id=%s AND region_id=%s AND discovered_at IS NULL
                    RETURNING region_id
                """, (self.world_id, region.id))
                if await cursor.fetchone():
                    await self._event(conn, region, "discovery")
                await conn.execute("""
                    INSERT INTO xlop_evolution_visit (world_id,region_id,profile_id,companion_id)
                    VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING
                """, (self.world_id, region.id, actor if kind == "human" else None,
                      actor if kind == "ai" else None))
            return await self._read(conn, region)

    async def name(self, region, actor_id, label):
        region = self._canonical(region)
        label = _label(label, 48)
        async with await self.store.connect() as conn:
            actor = await self._authors._authorized(conn, actor_id, "human")
            if actor is None:
                return None
            cursor = await conn.execute("""
                UPDATE xlop_evolution_region r SET name=%s
                WHERE r.world_id=%s AND r.region_id=%s AND r.name IS NULL AND EXISTS (
                    SELECT 1 FROM xlop_evolution_visit v WHERE v.world_id=r.world_id
                    AND v.region_id=r.region_id AND v.profile_id=%s
                ) RETURNING r.region_id
            """, (label, self.world_id, region.id, actor))
            if not await cursor.fetchone():
                return None
            await self._event(conn, region, "name", label)
            return await self._read(conn, region)

    async def propose(self, region, actor_id, kind, value) -> bool:
        """One moderated suggestion per kind and locality; it never edits terrain."""
        region = self._canonical(region)
        if not isinstance(kind, str) or kind not in KINDS:
            return False
        try:
            value = _label(value, 48)
        except ValueError:
            return False
        async with await self.store.connect() as conn:
            actor = await self._authors._authorized(conn, actor_id, "ai")
            if actor is None:
                return False
            cursor = await conn.execute("""
                INSERT INTO xlop_evolution_event (world_id, region_id, kind, label)
                SELECT %s,%s,%s,%s WHERE EXISTS (
                    SELECT 1 FROM xlop_evolution_visit WHERE world_id=%s
                    AND region_id=%s AND companion_id=%s
                ) ON CONFLICT DO NOTHING RETURNING region_id
            """, (self.world_id, region.id, kind + "_proposal", value,
                  self.world_id, region.id, actor))
            return bool(await cursor.fetchone())

    async def discovered(self):
        """Public outlines only; no terrain, private visits or account details."""
        async with await self.store.connect() as conn:
            result = await conn.execute("""
                SELECT region_id,name,dna->>'biome' FROM xlop_evolution_region
                WHERE world_id=%s AND discovered_at IS NOT NULL ORDER BY region_id LIMIT %s
            """, (self.world_id, len(self._regions)))
            rows = await result.fetchall()
        out = []
        for region_id, name, biome in rows:
            region = self._regions[region_id]
            out.append({"id": region_id, "x": region.x, "y": region.y, "width": region.width,
                        "height": region.height, "biome": biome, "discovered": True}
                       | ({"name": name} if name is not None else {}))
        return out

    async def history(self, region):
        """Public geographical facts only; pending fictional proposals stay private."""
        region = self._canonical(region)
        async with await self.store.connect() as conn:
            result = await conn.execute("""
                SELECT kind,label,at FROM xlop_evolution_event WHERE world_id=%s AND region_id=%s
                AND kind IN ('discovery','name') ORDER BY at,kind LIMIT %s
            """, (self.world_id, region.id, MAX_HISTORY))
            return [{"kind": kind, "label": label, "at": when.isoformat()}
                    for kind, label, when in await result.fetchall()]
