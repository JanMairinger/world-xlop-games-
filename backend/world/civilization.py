"""Additive, world-scoped settlement and inventory state for Infinite Genesis."""
from collections import Counter
import uuid

from psycopg.types.json import Jsonb
from .settlement_plan import OBJECT_KINDS as KINDS, plan

BUILDING_DETAILS = {
    "house": ("Dům", "Obydlí osadníků. Krov chrání před větrem a deštěm."),
    "well": ("Studna", "Společná studna stojí u cesty. Osadníci tu berou vodu."),
    "market": ("Tržiště", "Prostranství, kde se obyvatelé setkávají. Obchod zatím není otevřený."),
    "ruins": ("Ruiny", "Z bývalé stavby zůstalo několik kamenů a vzpomínka na její obyvatele."),
}
CAPACITY = 12
GROUND_CAP = 24
ACTION_BUDGET = 250_000


class JournalFull(Exception):
    pass


class Civilization:
    def __init__(self, state):
        self.state = state
        self.store = state.store
        self.engine = state.engine
        self.world = uuid.UUID(state.world_id)
        self.builder = None

    async def initialize(self):
        async with await self.store.connect() as conn:
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_civ_settlement (
                    world_id uuid NOT NULL, region_id text NOT NULL, dna jsonb NOT NULL,
                    PRIMARY KEY (world_id, region_id),
                    FOREIGN KEY (world_id, region_id) REFERENCES xlop_infinite_region(world_id, region_id)
                );
                CREATE TABLE IF NOT EXISTS xlop_civ_object (
                    world_id uuid NOT NULL, id uuid NOT NULL, region_id text NOT NULL,
                    kind text NOT NULL CHECK (kind IN ('snow_bloom','river_stone','sun_seed')),
                    x integer NOT NULL, y integer NOT NULL, owner_id uuid REFERENCES xlop_profile(id),
                    PRIMARY KEY (world_id, id),
                    FOREIGN KEY (world_id, region_id) REFERENCES xlop_civ_settlement(world_id, region_id)
                );
                CREATE INDEX IF NOT EXISTS xlop_civ_ground
                    ON xlop_civ_object(world_id,region_id) WHERE owner_id IS NULL;
                CREATE INDEX IF NOT EXISTS xlop_civ_inventory
                    ON xlop_civ_object(world_id,owner_id) WHERE owner_id IS NOT NULL;
                CREATE TABLE IF NOT EXISTS xlop_civ_budget (
                    world_id uuid PRIMARY KEY REFERENCES xlop_instance_identity(namespace_id),
                    used integer NOT NULL CHECK (used BETWEEN 0 AND 250000)
                );
                CREATE TABLE IF NOT EXISTS xlop_civ_event (
                    world_id uuid NOT NULL, region_id text NOT NULL, id uuid NOT NULL,
                    actor_id uuid NOT NULL REFERENCES xlop_profile(id), action text NOT NULL
                        CHECK (action IN ('settlement','pickup','drop')),
                    object_id uuid, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                    PRIMARY KEY (world_id,actor_id,id),
                    FOREIGN KEY (world_id, region_id) REFERENCES xlop_civ_settlement(world_id, region_id),
                    FOREIGN KEY (world_id, object_id) REFERENCES xlop_civ_object(world_id,id)
                );
                CREATE INDEX IF NOT EXISTS xlop_civ_actor_events
                    ON xlop_civ_event(world_id,actor_id,created_at DESC)
            """)

    async def initialize_ideas(self):
        async with await self.store.connect() as conn:
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_civ_idea (
                    lore_id uuid PRIMARY KEY REFERENCES xlop_imagination_lore(id) ON DELETE CASCADE,
                    world_id uuid NOT NULL, region_id text NOT NULL,
                    kind text NOT NULL CHECK (kind IN ('settlement','object')),
                    FOREIGN KEY (world_id, region_id) REFERENCES xlop_civ_settlement(world_id, region_id)
                )
            """)

    async def idea_site(self, world_id, profile_id):
        """Resolve the location from persisted player state, never the request body."""
        if world_id != self.state.world_id:
            return None
        actor = self.state._actor_id(profile_id, "human")
        if actor is None:
            return None
        async with await self.store.connect() as conn:
            if not await self.state._locked_actor(conn, actor, "human"):
                return None
            position = await self.state._get_position(conn, actor, "human")
            region = self.engine.region_at(*position) if position else None
            if region is None:
                return None
            result = await conn.execute("""
                SELECT dna->>'kind' FROM xlop_civ_settlement
                WHERE world_id=%s AND region_id=%s
            """, (self.world, region.id))
            row = await result.fetchone()
        dna = self.engine.dna(region)
        if not row or not dna or row[0] not in ("hamlet", "village", "town"):
            return None
        return region.id, dna["biome"], row[0]

    async def _ensure(self, conn, actor, region):
        # Four unused cells can be admitted as a Dream, but ordinary
        # settlements never overwrite/occupy its authored sites.
        dream = getattr(self.engine,"dream",None)
        if dream and dream.inside(region.x,region.y):
            return
        found = await conn.execute("""
            SELECT 1 FROM xlop_infinite_region WHERE world_id=%s AND region_id=%s
                AND discovered_at IS NOT NULL FOR UPDATE
        """, (self.world, region.id))
        if not await found.fetchone():
            return
        found = await conn.execute("""
            SELECT 1 FROM xlop_civ_settlement WHERE world_id=%s AND region_id=%s
        """, (self.world, region.id))
        if await found.fetchone():
            return
        draft = plan(region, self.engine)
        if draft is None:
            return
        objects = draft.pop("objects")
        await conn.execute("INSERT INTO xlop_civ_settlement VALUES (%s,%s,%s)",
                           (self.world, region.id, Jsonb(draft)))
        for index, obj in enumerate(objects):
            if obj["kind"] not in KINDS or self.engine.region_at(obj["x"], obj["y"]) != region or not self.engine.passable(obj["x"], obj["y"]):
                raise ValueError("Invalid deterministic settlement object")
            object_id = uuid.uuid5(self.world, f"civ:v1:{region.id}:{index}")
            await conn.execute("""
                INSERT INTO xlop_civ_object (world_id,id,region_id,kind,x,y) VALUES (%s,%s,%s,%s,%s,%s)
            """, (self.world, object_id, region.id, obj["kind"], obj["x"], obj["y"]))
        await self._event(conn, region, uuid.uuid5(self.world, f"civ:v1:event:{region.id}"), actor, "settlement")

    async def _event(self, conn, region, request, actor, action, object_id=None):
        await conn.execute("""
            INSERT INTO xlop_civ_event (world_id,region_id,id,actor_id,action,object_id)
            VALUES (%s,%s,%s,%s,%s,%s)
        """, (self.world, region.id, request, actor, action, object_id))

    def _building_id(self, region, version, building):
        return uuid.uuid5(self.world, f"civ:building:{version}:{region.id}:"
                                     f"{building['x']}:{building['y']}:{building['kind']}")

    async def inspect_building(self, player, data):
        if set(data) != {"type", "building_id"}:
            return "invalid_building", None
        target = self._uuid(data["building_id"])
        if target is None or target.version != 5:
            return "invalid_building", None
        region = self.engine.region_at(player.x, player.y)
        if region is None:
            return "building_distance", None
        async with await self.store.connect() as conn:
            found = await conn.execute("""
                SELECT dna FROM xlop_civ_settlement WHERE world_id=%s AND region_id=%s
            """, (self.world, region.id))
            row = await found.fetchone()
            extra = await self.builder.overlay(conn, region.id) if row and self.builder else []
        if row:
            settlement = row[0]
            for building in settlement["buildings"] + extra:
                distance = abs(player.x-building["x"]) + abs(player.y-building["y"])
                if (distance <= 1 and building["kind"] in BUILDING_DETAILS
                        and self._building_id(region, settlement["version"], building) == target):
                    label, text = BUILDING_DETAILS[building["kind"]]
                    return None, {"type": "civilization_building", "region": region.id,
                                  "building_id": str(target), "label": label, "text": text}
        # Do not distinguish a hidden/foreign building from an out-of-range one.
        return "building_distance", None

    async def view(self, player, *, admit=False):
        region = self.engine.region_at(player.x, player.y)
        actor = self.state._actor_id(player.id, player.kind) if player.kind == "human" else None
        settlement, objects, inventory = None, [], Counter()
        async with await self.store.connect() as conn:
            if region:
                if admit and actor and await self.state._verified_region(conn, region, actor):
                    await self._ensure(conn, actor, region)
                found = await conn.execute("""
                    SELECT dna FROM xlop_civ_settlement WHERE world_id=%s AND region_id=%s
                """, (self.world, region.id))
                row = await found.fetchone()
                if row:
                    settlement = row[0]
                    extra = await self.builder.overlay(conn, region.id) if self.builder else []
                    settlement = {**settlement, "buildings": [
                        {**building, "id": str(self._building_id(region, settlement["version"], building))}
                        for building in settlement["buildings"] + extra
                    ]}
                    found = await conn.execute("""
                        SELECT id,kind,x,y FROM xlop_civ_object
                        WHERE world_id=%s AND region_id=%s AND owner_id IS NULL
                        ORDER BY id LIMIT %s
                    """, (self.world, region.id, GROUND_CAP))
                    objects = [{"id": str(key), "kind": kind, "x": x, "y": y}
                               for key, kind, x, y in await found.fetchall()]
            if actor:
                found = await conn.execute("""
                    SELECT kind FROM xlop_civ_object WHERE world_id=%s AND owner_id=%s LIMIT %s
                """, (self.world, actor, CAPACITY))
                inventory.update(row[0] for row in await found.fetchall())
        return {"type": "civilization", "region": region.id if region else None, "settlement": settlement,
                "objects": objects, "inventory": [{"kind": k, "count": n} for k, n in sorted(inventory.items())]}

    @staticmethod
    def _uuid(raw):
        if not isinstance(raw, str) or len(raw) != 36:
            return None
        try:
            return uuid.UUID(raw)
        except ValueError:
            return None

    async def change(self, player, data):
        pickup = data["type"] == "civilization_pickup"
        field = "object_id" if pickup else "kind"
        if set(data) != {"type", "request_id", field}:
            return "invalid_object"
        request = self._uuid(data["request_id"])
        value = data[field]
        if pickup:
            value = self._uuid(value)
        elif not isinstance(value, str) or value not in KINDS:
            value = None
        if request is None or request.version != 4 or value is None:
            return "invalid_object"
        actor = self.state._actor_id(player.id, "human")
        if player.kind != "human" or actor is None:
            return "object_auth"
        async with await self.store.connect() as conn:
            if not await self.state._locked_actor(conn, actor, "human"):
                return "object_auth"
            found = await conn.execute("""
                SELECT 1 FROM xlop_civ_event WHERE world_id=%s AND actor_id=%s AND id=%s
            """, (self.world, actor, request))
            if await found.fetchone():
                return None
            recent = await conn.execute("""
                SELECT 1 FROM xlop_civ_event WHERE world_id=%s AND actor_id=%s
                AND created_at >= clock_timestamp() - interval '10 seconds'
                OFFSET 7 LIMIT 1
            """, (self.world, actor))
            if await recent.fetchone():
                return "object_rate"
            position = await self.state._get_position(conn, actor, "human")
            if position is None or position != (player.x, player.y):
                return "object_distance"
            x, y = position
            region = self.engine.region_at(x, y)
            if region is None:
                return "object_region"
            result = await conn.execute("""
                SELECT 1 FROM xlop_civ_settlement WHERE world_id=%s AND region_id=%s FOR UPDATE
            """, (self.world, region.id))
            if not await result.fetchone():
                return "object_region"
            # Roll back object and event together if the world's journal is full.
            try:
                async with conn.transaction():
                    error = await self._apply(conn, pickup, actor, region, request, value, x, y)
                    if error:
                        return error
                    result = await conn.execute("""
                        INSERT INTO xlop_civ_budget (world_id,used) VALUES (%s,1)
                        ON CONFLICT (world_id) DO UPDATE SET used=xlop_civ_budget.used+1
                        WHERE xlop_civ_budget.used < %s RETURNING used
                    """, (self.world, ACTION_BUDGET))
                    if not await result.fetchone():
                        raise JournalFull
            except JournalFull:
                return "object_budget"
        return None

    async def _apply(self, conn, pickup, actor, region, request, value, x, y):
        if pickup:
            result = await conn.execute("""
                SELECT count(*) FROM xlop_civ_object WHERE world_id=%s AND owner_id=%s
            """, (self.world, actor))
            if (await result.fetchone())[0] >= CAPACITY:
                return "object_capacity"
            result = await conn.execute("""
                UPDATE xlop_civ_object SET owner_id=%s WHERE
                world_id=%s AND region_id=%s AND id=%s AND owner_id IS NULL
                AND abs(x-%s)+abs(y-%s)<=1 RETURNING id
            """, (actor, self.world, region.id, value, x, y))
            if not await result.fetchone():
                return "object_distance"
            object_id = value
        else:
            # Both writes hold the settlement row lock. After a construction
            # commits, its tile is no longer available for a loose object.
            if self.builder and any(
                (building["x"], building["y"]) == (x, y)
                for building in await self.builder.overlay(conn, region.id)
            ):
                return "object_building"
            result = await conn.execute("""
                SELECT count(*) FROM xlop_civ_object
                WHERE world_id=%s AND region_id=%s AND owner_id IS NULL
            """, (self.world, region.id))
            if (await result.fetchone())[0] >= GROUND_CAP:
                return "object_capacity"
            result = await conn.execute("""
                SELECT id FROM xlop_civ_object
                WHERE world_id=%s AND owner_id=%s AND kind=%s ORDER BY id LIMIT 1
            """, (self.world, actor, value))
            chosen = await result.fetchone()
            if not chosen:
                return "object_missing"
            object_id = chosen[0]
            await conn.execute("""
                UPDATE xlop_civ_object SET owner_id=NULL,region_id=%s,x=%s,y=%s
                WHERE world_id=%s AND id=%s
            """, (region.id, x, y, self.world, object_id))
        await self._event(conn, region, request, actor, "pickup" if pickup else "drop", object_id)
        return None
