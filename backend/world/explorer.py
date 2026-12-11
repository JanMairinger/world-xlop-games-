"""First optional village adventure; no model, item economy, or client-owned progress."""
from collections import OrderedDict

POND = (8, 15)  # Walkable east bank, entirely inside the original 2D/3D village.
DONE = 3
GUEST_CAPACITY = 256


class Explorer:
    def __init__(self, world, identity, store):
        self.world = world
        self.world_id = identity.world_id if identity else None
        self.store = store
        self.guests = OrderedDict()

    @staticmethod
    def available(world):
        sign = world.data["sign"]
        return (world.id == "gemma-village" and (world.width, world.height) == (30, 20)
                and (sign["x"], sign["y"]) == (13, 10)
                and world.passable(sign["x"], sign["y"]) and world.passable(*POND))

    async def initialize(self):
        if not self.world_id:
            return
        async with await self.store.connect() as conn:
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_explorer (
                    world_id uuid NOT NULL REFERENCES xlop_instance_identity(namespace_id),
                    profile_id uuid NOT NULL REFERENCES xlop_profile(id) ON DELETE CASCADE,
                    stage smallint NOT NULL CHECK (stage BETWEEN 1 AND 3),
                    PRIMARY KEY (world_id, profile_id)
                )
            """)

    async def load(self, player):
        if player.kind == "guest":
            stage = self.guests.get(player.id, 0)
            if stage:
                self.guests.move_to_end(player.id)
            return stage
        async with await self.store.connect() as conn:
            row = await (await conn.execute("""
                SELECT stage FROM xlop_explorer WHERE world_id=%s AND profile_id=%s
            """, (self.world_id, player.id))).fetchone()
        return row[0] if row else 0

    def near(self, player, stage):
        sign = self.world.data["sign"]
        x, y = POND if stage == 1 else (sign["x"], sign["y"])
        return abs(player.x - x) + abs(player.y - y) <= 1

    async def advance(self, player, stage):
        if stage == DONE or not self.near(player, stage):
            return stage
        target = stage + 1
        if player.kind == "guest":
            self.remember(player, target)
            return target
        async with await self.store.connect() as conn:
            if stage == 0:
                row = await (await conn.execute("""
                    INSERT INTO xlop_explorer (world_id, profile_id, stage)
                    SELECT world_id,id,1 FROM xlop_profile WHERE world_id=%s AND id=%s
                    ON CONFLICT DO NOTHING RETURNING stage
                """, (self.world_id, player.id))).fetchone()
            else:
                row = await (await conn.execute("""
                    UPDATE xlop_explorer SET stage=%s
                    WHERE world_id=%s AND profile_id=%s AND stage=%s RETURNING stage
                """, (target, self.world_id, player.id, stage))).fetchone()
            if row:
                return row[0]
            current = await (await conn.execute("""
                SELECT stage FROM xlop_explorer WHERE world_id=%s AND profile_id=%s
            """, (self.world_id, player.id))).fetchone()
        return current[0] if current else 0

    def remember(self, player, stage):
        if player.kind != "guest" or not stage:
            return
        self.guests[player.id] = stage
        self.guests.move_to_end(player.id)
        while len(self.guests) > GUEST_CAPACITY:
            self.guests.popitem(last=False)
