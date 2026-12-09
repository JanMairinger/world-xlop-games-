"""Append-only Genesis configuration, visits and moderated geography metadata."""
from contextlib import asynccontextmanager
import re
import unicodedata
import uuid

from .genesis import GENERATOR_VERSION, Genesis

_SEED = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", re.ASCII)


def _label(value: object, size: int) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= size:
        raise ValueError("Invalid Genesis label length")
    clean = unicodedata.normalize("NFC", value.strip())
    if len(clean) > size or not any(c.isalnum() for c in clean) or any(
        c not in " -'’" and unicodedata.category(c)[0] not in "LMN" for c in clean
    ):
        raise ValueError("Invalid Genesis label")
    return clean


class GenesisState:
    """Store overlays only; an authenticated caller establishes actual arrival."""

    def __init__(self, store, identity):
        self.store, self.identity = store, identity
        self._region_ids: frozenset[str] = frozenset()

    @property
    def world_id(self):
        return self.identity.world_id

    async def initialize(self, requested_seed: str | None = None) -> str:
        if requested_seed is not None and (
            not isinstance(requested_seed, str) or not _SEED.fullmatch(requested_seed)
        ):
            raise ValueError("Invalid Genesis seed")
        async with await self.store.connect() as conn:
            # Serialized DDL protects concurrent initializes in a shared database.
            await conn.execute("SELECT pg_advisory_xact_lock(8104, 1)")
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_genesis_config (
                    world_id uuid PRIMARY KEY REFERENCES xlop_instance_identity(namespace_id),
                    version integer NOT NULL CHECK (version > 0),
                    seed varchar(64) NOT NULL,
                    created_at timestamptz NOT NULL DEFAULT now()
                )
            """)
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_genesis_region (
                    world_id uuid NOT NULL REFERENCES xlop_genesis_config(world_id),
                    region_id varchar(64) NOT NULL CHECK (region_id ~ '^[0-9a-f]{64}$'),
                    discovered_at timestamptz NOT NULL DEFAULT now(),
                    name varchar(48),
                    landmark varchar(64),
                    suggested_name varchar(48),
                    PRIMARY KEY (world_id, region_id)
                )
            """)
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_genesis_visit (
                    world_id uuid NOT NULL,
                    region_id varchar(64) NOT NULL,
                    profile_id uuid REFERENCES xlop_profile(id) ON DELETE CASCADE,
                    companion_id uuid REFERENCES xlop_companion(id) ON DELETE CASCADE,
                    visited_at timestamptz NOT NULL DEFAULT now(),
                    FOREIGN KEY (world_id, region_id)
                        REFERENCES xlop_genesis_region(world_id, region_id),
                    CHECK (num_nonnulls(profile_id, companion_id) = 1),
                    UNIQUE (world_id, region_id, profile_id),
                    UNIQUE (world_id, region_id, companion_id)
                )
            """)
            await conn.execute("""
                INSERT INTO xlop_genesis_config (world_id, version, seed) VALUES (%s, %s, %s)
                ON CONFLICT (world_id) DO NOTHING
            """, (self.world_id, GENERATOR_VERSION, requested_seed or uuid.uuid4().hex))
            result = await conn.execute(
                "SELECT version, seed FROM xlop_genesis_config WHERE world_id=%s", (self.world_id,)
            )
            version, seed = await result.fetchone()
            if version != GENERATOR_VERSION:
                raise RuntimeError("Stored Genesis version requires an explicit migration")
            if requested_seed is not None and requested_seed != seed:
                raise RuntimeError("Configured Genesis seed conflicts with the stored world seed")
            genesis = Genesis(seed, version=version)
        self._region_ids = frozenset(region.id for region in genesis.regions)
        return seed

    @asynccontextmanager
    async def _connection(self, conn):
        if conn is not None:
            yield conn
        else:
            async with await self.store.connect() as opened:
                yield opened

    async def _public(self, conn, region_id: str) -> dict:
        result = await conn.execute("""
            SELECT name, landmark, suggested_name FROM xlop_genesis_region
            WHERE world_id=%s AND region_id=%s
        """, (self.world_id, region_id))
        row = await result.fetchone()
        return ({"discovered": True} | {
            key: value for key, value in zip(("name", "landmark", "suggestedName"), row)
            if value is not None
        }) if row else {"discovered": False}

    async def _authorized(self, conn, actor_id: str, actor_kind: str) -> uuid.UUID | None:
        if actor_kind not in ("human", "ai") or not isinstance(actor_id, str):
            return None
        try:
            actor = uuid.UUID(actor_id)
        except ValueError:
            return None
        if actor_kind == "human":
            result = await conn.execute("""
                SELECT id FROM xlop_profile WHERE id=%s AND world_id=%s FOR KEY SHARE
            """, (actor, self.world_id))
        else:
            result = await conn.execute("""
                SELECT c.id FROM xlop_companion c JOIN xlop_profile p
                    ON p.id=c.owner_id AND p.world_id=c.world_id
                WHERE c.id=%s AND c.world_id=%s AND NOT c.paused FOR SHARE OF c, p
            """, (actor, self.world_id))
        return actor if await result.fetchone() else None

    async def read(self, region_id: str, *, conn=None) -> dict:
        if not isinstance(region_id, str) or region_id not in self._region_ids:
            return {"discovered": False}
        async with self._connection(conn) as sql:
            return await self._public(sql, region_id)

    async def discover(self, region_id: str, actor_id: str, actor_kind: str, *, conn=None) -> dict:
        if not isinstance(region_id, str) or region_id not in self._region_ids:
            return {"discovered": False}
        async with self._connection(conn) as sql:
            actor = await self._authorized(sql, actor_id, actor_kind)
            if actor is not None:
                await sql.execute("""
                    INSERT INTO xlop_genesis_region (world_id, region_id)
                    VALUES (%s, %s) ON CONFLICT DO NOTHING
                """, (self.world_id, region_id))
                await sql.execute("""
                    INSERT INTO xlop_genesis_visit (world_id, region_id, profile_id, companion_id)
                    VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING
                """, (self.world_id, region_id, actor if actor_kind == "human" else None,
                      actor if actor_kind == "ai" else None))
            return await self._public(sql, region_id)

    async def annotate(self, region_id: str, actor_id: str, actor_kind: str, *,
                       name: str | None = None, landmark: str | None = None, conn=None) -> dict | None:
        """A visit is required. AI contributions are unapproved suggestions only."""
        if (not isinstance(region_id, str) or region_id not in self._region_ids or actor_kind not in ("human", "ai")
                or (name is None and landmark is None) or (actor_kind == "ai" and landmark is not None)):
            return None
        if name is not None:
            name = _label(name, 48)
        if landmark is not None:
            landmark = _label(landmark, 64)
        async with self._connection(conn) as sql:
            actor = await self._authorized(sql, actor_id, actor_kind)
            if actor is None:
                return None
            if actor_kind == "human":
                result = await sql.execute("""
                    UPDATE xlop_genesis_region r
                    SET name=coalesce(r.name, %s), landmark=coalesce(r.landmark, %s)
                    WHERE r.world_id=%s AND r.region_id=%s AND EXISTS (
                        SELECT 1 FROM xlop_genesis_visit v WHERE v.world_id=r.world_id
                        AND v.region_id=r.region_id AND v.profile_id=%s
                    )
                """, (name, landmark, self.world_id, region_id, actor))
            else:
                result = await sql.execute("""
                    UPDATE xlop_genesis_region r SET suggested_name=coalesce(r.suggested_name, %s)
                    WHERE r.world_id=%s AND r.region_id=%s AND EXISTS (
                        SELECT 1 FROM xlop_genesis_visit v WHERE v.world_id=r.world_id
                        AND v.region_id=r.region_id AND v.companion_id=%s
                    )
                """, (name, self.world_id, region_id, actor))
            return await self._public(sql, region_id) if result.rowcount == 1 else None
