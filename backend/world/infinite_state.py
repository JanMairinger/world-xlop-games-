"""Additive storage for bounded, signed Infinite Genesis territory.

Only the movement authority may call these methods. Legacy geometry and
positions are untouched while a player explores the signed extension.
"""
import asyncio
import uuid

from psycopg import sql
from psycopg.types.json import Jsonb

from .evolution import SIMILARITY_THRESHOLD
from .evolution_state import MODEL_TIMEOUT, Provider
from .genesis_state import _label
from .planet import contains

VERSION = 3
DEFAULT_REGION_CAP = 32
MAX_REGION_CAP = 96
MAX_PENDING = 4
NOVELTY_SAMPLE = 6


class InfiniteState:
    def __init__(self, store, identity, engine, provider: Provider | None = None,
                 *, map_id: str = "gemma-village", region_cap: int = DEFAULT_REGION_CAP):
        if type(region_cap) is not int or not 1 <= region_cap <= MAX_REGION_CAP:
            raise ValueError("Invalid Infinite Genesis region quota")
        self.store, self.identity, self.engine, self.provider = store, identity, engine, provider
        self.map_id, self.region_cap = map_id, region_cap
        self._known = set()
        self._pending: dict[str, asyncio.Task] = {}
        self._provider_lock = asyncio.Lock()

    @property
    def world_id(self):
        return self.identity.world_id

    def _canonical(self, region):
        try:
            candidate = self.engine.region_at(region.x, region.y)
        except AttributeError as exc:
            raise ValueError("Invalid Infinite Genesis region") from exc
        if candidate is None or candidate != region:
            raise ValueError("Invalid Infinite Genesis region")
        return candidate

    def _from_row(self, x, y, region_id):
        region = self.engine.region_at(x, y)
        if region is None or (region.x, region.y, region.id) != (x, y, region_id):
            raise RuntimeError("Stored Infinite Genesis geography is incompatible with configured bounds or seed")
        return region

    async def initialize(self):
        async with await self.store.connect() as conn:
            await conn.execute("SELECT pg_advisory_xact_lock(8104, 3)")
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_infinite_region (
                    world_id uuid NOT NULL REFERENCES xlop_genesis_config(world_id),
                    region_id varchar(64) NOT NULL CHECK (region_id ~ '^[0-9a-f]{64}$'),
                    x integer NOT NULL CHECK (x >= -128 AND x <= 255 AND x % 32 = 0),
                    y integer NOT NULL CHECK (y >= -128 AND y <= 191 AND y % 32 = 0),
                    version integer NOT NULL CHECK (version = 3),
                    dna jsonb NOT NULL CHECK (jsonb_typeof(dna) = 'object'),
                    source text NOT NULL CHECK (source IN ('deterministic','ollama')),
                    created_at timestamptz NOT NULL DEFAULT now(),
                    discovered_at timestamptz,
                    name varchar(48),
                    PRIMARY KEY (world_id, region_id),
                    UNIQUE (world_id, x, y)
                )
            """)
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_infinite_position (
                    world_id uuid NOT NULL REFERENCES xlop_genesis_config(world_id),
                    kind text NOT NULL CHECK (kind IN ('human','guest')),
                    actor_id uuid NOT NULL,
                    profile_id uuid GENERATED ALWAYS AS
                        (CASE WHEN kind='human' THEN actor_id ELSE NULL END) STORED
                        REFERENCES xlop_profile(id) ON DELETE CASCADE,
                    guest_id uuid GENERATED ALWAYS AS
                        (CASE WHEN kind='guest' THEN actor_id ELSE NULL END) STORED
                        REFERENCES xlop_guest(id) ON DELETE CASCADE,
                    x integer NOT NULL CHECK (x BETWEEN -128 AND 255),
                    y integer NOT NULL CHECK (y BETWEEN -128 AND 191),
                    PRIMARY KEY (world_id, kind, actor_id),
                    CHECK (x NOT BETWEEN 0 AND 127 OR y NOT BETWEEN 0 AND 63)
                )
            """)
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_infinite_visit (
                    world_id uuid NOT NULL,
                    region_id varchar(64) NOT NULL,
                    profile_id uuid NOT NULL REFERENCES xlop_profile(id) ON DELETE CASCADE,
                    first_seen timestamptz NOT NULL DEFAULT now(),
                    PRIMARY KEY (world_id, region_id, profile_id),
                    FOREIGN KEY (world_id, region_id) REFERENCES xlop_infinite_region(world_id, region_id)
                )
            """)
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_infinite_event (
                    world_id uuid NOT NULL,
                    region_id varchar(64) NOT NULL,
                    kind text NOT NULL CHECK (kind IN ('discovery','name')),
                    label varchar(48),
                    at timestamptz NOT NULL DEFAULT now(),
                    PRIMARY KEY (world_id, region_id, kind),
                    FOREIGN KEY (world_id, region_id) REFERENCES xlop_infinite_region(world_id, region_id)
                )
            """)
            result = await conn.execute("""
                SELECT region_id,x,y,dna
                FROM xlop_infinite_region WHERE world_id=%s LIMIT %s
            """, (self.world_id, MAX_REGION_CAP + 1))
            rows = await result.fetchall()
        if len(rows) > self.region_cap:
            raise RuntimeError("Infinite Genesis region quota is below the persisted world size")
        for region_id, x, y, dna in rows:
            self.engine.commit(self._from_row(x, y, region_id), dna)
            self._known.add(region_id)

    async def close(self):
        tasks = tuple(self._pending.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def can_prepare(self, region) -> bool:
        region = self._canonical(region)
        return (self.engine.dna(region) is not None or region.id in self._pending
                or len(self._known) < self.region_cap)

    async def at_capacity(self) -> bool:
        if len(self._known) >= self.region_cap:
            return True
        async with await self.store.connect() as conn:
            found = await conn.execute(
                "SELECT count(*) FROM xlop_infinite_region WHERE world_id=%s", (self.world_id,)
            )
            count, = await found.fetchone()
        return count >= self.region_cap

    async def ensure(self, region):
        region = self._canonical(region)
        dna = self.engine.dna(region)
        if dna is not None:
            return dna
        pending = self._pending.get(region.id)
        if pending is None:
            if len(self._known) >= self.region_cap or len(self._pending) >= MAX_PENDING:
                return None
            self._pending[region.id] = pending = asyncio.create_task(self._ensure(region))

            def completed(task):
                if self._pending.get(region.id) is task:
                    del self._pending[region.id]
                if not task.cancelled():
                    task.exception()  # A disconnected observer never leaks a task exception.

            pending.add_done_callback(completed)
        return await asyncio.shield(pending)

    async def _ensure(self, region):
        source, dna = "deterministic", None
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
            # One transactional quota and first-write winner even across
            # processes, without holding a database connection for inference.
            await conn.execute("""
                SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 810406))
            """, (self.world_id,))
            found = await conn.execute("""
                SELECT dna FROM xlop_infinite_region WHERE world_id=%s AND region_id=%s
            """, (self.world_id, region.id))
            existing = await found.fetchone()
            if existing is not None:
                dna, = existing
            else:
                found = await conn.execute("""
                    SELECT count(*) FROM xlop_infinite_region WHERE world_id=%s
                """, (self.world_id,))
                count, = await found.fetchone()
                if count >= self.region_cap:
                    return None
                if source == "ollama":
                    found = await conn.execute("""
                        SELECT region_id,x,y,dna FROM xlop_infinite_region
                        WHERE world_id=%s
                        ORDER BY abs(x-%s)+abs(y-%s),region_id LIMIT %s
                    """, (self.world_id, region.x, region.y, NOVELTY_SAMPLE))
                    for other_id, x, y, other_dna in await found.fetchall():
                        other = self._from_row(x, y, other_id)
                        compare = getattr(self.engine, "similarity", None)
                        if (other_dna == dna or compare is not None
                                and compare(region, dna, other, other_dna) >= SIMILARITY_THRESHOLD):
                            dna, source = self.engine.prepare(region, None), "deterministic"
                            break
                await conn.execute("""
                    INSERT INTO xlop_infinite_region (world_id,region_id,x,y,version,dna,source)
                    VALUES (%s,%s,%s,%s,%s,%s,%s)
                """, (self.world_id, region.id, region.x, region.y, VERSION, Jsonb(dna), source))
        self.engine.commit(region, dna)
        self._known.add(region.id)
        return self.engine.dna(region)

    async def _read(self, conn, region):
        found = await conn.execute("""
            SELECT discovered_at IS NOT NULL,name,dna->>'biome',source
            FROM xlop_infinite_region WHERE world_id=%s AND region_id=%s
        """, (self.world_id, region.id))
        row = await found.fetchone()
        if row is None:
            return {"discovered": False}
        discovered, name, biome, source = row
        return ({"discovered": discovered, "biome": biome, "dnaSource": source}
                | ({"name": name} if name is not None else {}))

    async def read(self, region):
        region = self._canonical(region)
        async with await self.store.connect() as conn:
            return await self._read(conn, region)

    @staticmethod
    def _actor_id(player_id, kind):
        if not isinstance(player_id, str) or kind not in ("human", "guest"):
            return None
        try:
            return uuid.UUID(player_id)
        except ValueError:
            return None

    async def _locked_actor(self, conn, actor, kind):
        if kind == "human":
            query = await conn.execute("""
                SELECT id FROM xlop_profile WHERE id=%s AND world_id=%s FOR UPDATE
            """, (actor, self.world_id))
        else:
            query = await conn.execute("""
                SELECT g.id FROM xlop_guest g JOIN xlop_instance_identity w ON g.world_id=w.map_id
                WHERE g.id=%s AND g.world_id=%s AND w.namespace_id=%s FOR UPDATE OF g
            """, (actor, self.map_id, self.world_id))
        return await query.fetchone() is not None

    async def _get_position(self, conn, actor, kind):
        found = await conn.execute("""
            SELECT x,y FROM xlop_infinite_position WHERE world_id=%s AND kind=%s AND actor_id=%s
        """, (self.world_id, kind, actor))
        return await found.fetchone()

    async def get_position(self, player_id, kind):
        actor = self._actor_id(player_id, kind)
        if actor is None:
            return None
        async with await self.store.connect() as conn:
            if not await self._locked_actor(conn, actor, kind):
                return None
            return await self._get_position(conn, actor, kind)

    async def move_position(self, player_id, kind, x, y):
        """Persist a signed tile or atomically exit to a server-validated old tile."""
        actor = self._actor_id(player_id, kind)
        if actor is None or not contains(x, y):
            return False
        region = self.engine.region_at(x, y)
        if region is None and not (0 <= x < 128 and 0 <= y < 64):
            return False
        if region is not None and not self.engine.passable(x, y):
            return False
        async with await self.store.connect() as conn:
            if not await self._locked_actor(conn, actor, kind):
                return False
            if region is not None:
                await conn.execute("""
                    INSERT INTO xlop_infinite_position (world_id,kind,actor_id,x,y)
                    VALUES (%s,%s,%s,%s,%s) ON CONFLICT (world_id,kind,actor_id)
                    DO UPDATE SET x=EXCLUDED.x,y=EXCLUDED.y
                """, (self.world_id, kind, actor, x, y))
            else:
                table = sql.Identifier("xlop_profile" if kind == "human" else "xlop_guest")
                updated_at = sql.SQL(",updated_at=now()") if kind == "guest" else sql.SQL("")
                await conn.execute(sql.SQL("UPDATE {} SET x=%s,y=%s{} WHERE id=%s").format(table, updated_at),
                                   (x, y, actor))
                await conn.execute("""
                    DELETE FROM xlop_infinite_position WHERE world_id=%s AND kind=%s AND actor_id=%s
                """, (self.world_id, kind, actor))
        return True

    async def _verified_region(self, conn, region, actor):
        if actor is None or not await self._locked_actor(conn, actor, "human"):
            return False
        position = await self._get_position(conn, actor, "human")
        return position is not None and self.engine.region_at(*position) == region

    async def record(self, region, actor_id, kind):
        region = self._canonical(region)
        actor = self._actor_id(actor_id, kind) if kind == "human" else None
        async with await self.store.connect() as conn:
            if await self._verified_region(conn, region, actor):
                found = await conn.execute("""
                    UPDATE xlop_infinite_region SET discovered_at=now()
                    WHERE world_id=%s AND region_id=%s AND discovered_at IS NULL
                    RETURNING region_id
                """, (self.world_id, region.id))
                if await found.fetchone():
                    await conn.execute("""
                        INSERT INTO xlop_infinite_event (world_id,region_id,kind)
                        VALUES (%s,%s,'discovery') ON CONFLICT DO NOTHING
                    """, (self.world_id, region.id))
                await conn.execute("""
                    INSERT INTO xlop_infinite_visit (world_id,region_id,profile_id)
                    VALUES (%s,%s,%s) ON CONFLICT DO NOTHING
                """, (self.world_id, region.id, actor))
            return await self._read(conn, region)

    async def name(self, region, actor_id, label):
        region = self._canonical(region)
        label = _label(label, 48)
        actor = self._actor_id(actor_id, "human")
        async with await self.store.connect() as conn:
            if not await self._verified_region(conn, region, actor):
                return None
            found = await conn.execute("""
                UPDATE xlop_infinite_region r SET name=%s
                WHERE r.world_id=%s AND r.region_id=%s AND r.name IS NULL
                AND EXISTS (SELECT 1 FROM xlop_infinite_visit v
                    WHERE v.world_id=r.world_id AND v.region_id=r.region_id AND v.profile_id=%s)
                RETURNING region_id
            """, (label, self.world_id, region.id, actor))
            if not await found.fetchone():
                return None
            await conn.execute("""
                INSERT INTO xlop_infinite_event (world_id,region_id,kind,label) VALUES (%s,%s,'name',%s)
            """, (self.world_id, region.id, label))
            return await self._read(conn, region)

    async def discovered(self):
        async with await self.store.connect() as conn:
            found = await conn.execute("""
                SELECT region_id,x,y,name,dna->>'biome'
                FROM xlop_infinite_region WHERE world_id=%s AND discovered_at IS NOT NULL
                ORDER BY region_id LIMIT %s
            """, (self.world_id, self.region_cap))
            rows = await found.fetchall()
        regions = []
        for region_id, x, y, name, biome in rows:
            region = self._from_row(x, y, region_id)
            regions.append({"id": region_id, "x": x, "y": y, "width": region.width,
                            "height": region.height, "version": VERSION, "biome": biome,
                            "discovered": True} | ({"name": name} if name is not None else {}))
        return regions
