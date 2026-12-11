"""Bounded opt-in construction by one paired companion in the signed frontier."""
from dataclasses import dataclass
import uuid

CHOICES = {
    "build_house": ("house", "Postav domek"),
    "build_well": ("well", "Postav studnu"),
}
WORLD_CAP = 12


@dataclass(frozen=True)
class Offer:
    id: uuid.UUID
    actor: str
    region: str
    x: int
    y: int


class Builder:
    def __init__(self, civilization, configured_actor):
        self.civ = civilization
        self.store, self.world, self.engine = civilization.store, civilization.world, civilization.engine
        self.actor = str(uuid.UUID(configured_actor)) if configured_actor else None

    async def initialize(self):
        async with await self.store.connect() as conn:
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_civ_construction (
                    world_id uuid NOT NULL, region_id text NOT NULL,
                    id uuid NOT NULL,
                    actor_id uuid NOT NULL, actor_name varchar(24) NOT NULL,
                    place varchar(120) NOT NULL,
                    kind text NOT NULL CHECK (kind IN ('house','well')),
                    x integer NOT NULL, y integer NOT NULL,
                    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                    PRIMARY KEY (world_id, region_id),
                    UNIQUE (world_id, id),
                    FOREIGN KEY (world_id, region_id) REFERENCES xlop_civ_settlement(world_id, region_id)
                );
                CREATE TABLE IF NOT EXISTS xlop_civ_construction_budget (
                    world_id uuid PRIMARY KEY REFERENCES xlop_instance_identity(namespace_id),
                    request_id uuid NOT NULL, next_at timestamptz NOT NULL
                )
            """)

    def enabled(self, actor):
        return bool(self.actor and actor["id"] == self.actor and actor["worldId"] == str(self.world))

    @staticmethod
    def _tile(value):
        return value["x"], value["y"]

    async def _plots(self, conn, region_id, plan, occupied):
        roads = set(map(self._tile, plan["paths"]))
        used = roads | set(map(self._tile, plan["buildings"])) | set(occupied)
        rows = await conn.execute("""
            SELECT x,y FROM xlop_civ_object
            WHERE world_id=%s AND region_id=%s AND owner_id IS NULL
        """, (self.world, region_id))
        used.update(await rows.fetchall())
        edges = {(x+dx,y+dy) for x,y in roads for dx,dy in ((0,-1),(-1,0),(1,0),(0,1))}
        for point in sorted(edges - used):
            region = self.engine.region_at(*point)
            if region is None or region.id != region_id or not self.engine.passable(*point):
                continue
            dna = self.engine.dna(region)
            landmark = self.engine.landmark(region, dna) if dna else None
            if landmark is None or point != landmark[1:]:
                yield point

    async def _authorized(self, conn, actor):
        row = await (await conn.execute("""
            SELECT 1 FROM xlop_companion WHERE world_id=%s AND id=%s
            AND autonomy_enabled AND sharing AND NOT paused
            AND lease_hash IS NOT NULL AND lease_expiry > clock_timestamp()
            FOR UPDATE
        """, (self.world, actor["id"]))).fetchone()
        return row is not None

    async def offer(self, actor, occupied):
        if not self.enabled(actor):
            return None
        async with await self.store.connect() as conn:
            if not await self._authorized(conn, actor):
                return None
            available = await (await conn.execute("""
                SELECT 1 FROM xlop_civ_settlement s JOIN xlop_infinite_region r USING (world_id,region_id)
                LEFT JOIN xlop_civ_construction b USING (world_id,region_id)
                WHERE s.world_id=%s AND r.discovered_at IS NOT NULL AND b.id IS NULL LIMIT 1
            """, (self.world,))).fetchone()
            if not available:
                return None
            # Even an unsuccessful turn consumes this world's persisted attempt.
            # Players can explore normally; only the configured companion asks.
            request_id = uuid.uuid4()
            ticket = await conn.execute("""
                INSERT INTO xlop_civ_construction_budget (world_id,request_id,next_at)
                VALUES (%s,%s,clock_timestamp()+interval '30 minutes')
                ON CONFLICT (world_id) DO UPDATE SET request_id=EXCLUDED.request_id,next_at=EXCLUDED.next_at
                WHERE xlop_civ_construction_budget.next_at <= clock_timestamp()
                RETURNING request_id
            """, (self.world, request_id))
            if not await ticket.fetchone():
                return None
            count = await conn.execute("SELECT COUNT(*) FROM xlop_civ_construction WHERE world_id=%s", (self.world,))
            if (await count.fetchone())[0] >= WORLD_CAP:
                return None
            rows = await conn.execute("""
                SELECT s.region_id,s.dna FROM xlop_civ_settlement s
                JOIN xlop_infinite_region r USING (world_id,region_id)
                LEFT JOIN xlop_civ_construction b USING (world_id,region_id)
                WHERE s.world_id=%s AND r.discovered_at IS NOT NULL AND b.id IS NULL
                ORDER BY r.discovered_at,s.region_id LIMIT 32
            """, (self.world,))
            for region_id, plan in await rows.fetchall():
                point = await anext(self._plots(conn, region_id, plan, occupied), None)
                if point:
                    return Offer(request_id, actor["id"], region_id, *point)
        return None

    async def construct(self, actor, offer, goal_id, occupied, *, on_insert=None):
        choice = CHOICES.get(goal_id) if isinstance(goal_id, str) else None
        if not choice or not self.enabled(actor) or not isinstance(offer, Offer) or offer.actor != actor["id"]:
            return False
        async with await self.store.connect() as conn:
            if not await self._authorized(conn, actor):
                return False
            ticket = await conn.execute("""
                SELECT 1 FROM xlop_civ_construction_budget
                WHERE world_id=%s AND request_id=%s
                AND next_at > clock_timestamp()+interval '29 minutes' FOR UPDATE
            """, (self.world, offer.id))
            if not await ticket.fetchone():
                return False
            count = await conn.execute("SELECT COUNT(*) FROM xlop_civ_construction WHERE world_id=%s", (self.world,))
            if (await count.fetchone())[0] >= WORLD_CAP:
                return False
            found = await conn.execute("""
                SELECT s.dna FROM xlop_civ_settlement s JOIN xlop_infinite_region r USING (world_id,region_id)
                WHERE s.world_id=%s AND s.region_id=%s AND r.discovered_at IS NOT NULL FOR UPDATE OF s
            """, (self.world, offer.region))
            row = await found.fetchone()
            if not row:
                return False
            plan = row[0]
            async for point in self._plots(conn, offer.region, plan, occupied):
                if point == (offer.x, offer.y):
                    break
            else:
                return False
            built = await conn.execute("""
                INSERT INTO xlop_civ_construction (world_id,region_id,id,actor_id,actor_name,place,kind,x,y)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id
            """, (self.world, offer.region, offer.id, actor["id"], actor["name"], plan["name"],
                  choice[0], offer.x, offer.y))
            inserted = await built.fetchone() is not None
            if inserted and on_insert:
                await on_insert(conn)
            return inserted

    async def overlay(self, conn, region_id):
        row = await (await conn.execute("""
            SELECT kind,x,y FROM xlop_civ_construction WHERE world_id=%s AND region_id=%s
        """, (self.world, region_id))).fetchone()
        return [{"kind": row[0], "x": row[1], "y": row[2]}] if row else []

    async def events(self, conn):
        cursor = await conn.execute("""
            SELECT id,actor_id,actor_name,'construction',place,created_at
            FROM xlop_civ_construction WHERE world_id=%s ORDER BY created_at DESC LIMIT %s
        """, (self.world, WORLD_CAP))
        return await cursor.fetchall()
