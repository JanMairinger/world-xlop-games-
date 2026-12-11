"""Populate one genuine free plot and one inventory item in the pinned synthetic world only."""
import asyncio
import hashlib
import os
import uuid

from world.civilization import Civilization
from world.construction import Builder
from world.identity import IdentityService
from world.infinite import Infinite
from world.infinite_state import InfiniteState
from world.storage import PostgresStore

FIXTURE = "213fb84e-f282-4bc4-a105-32af1cbe6ecc"


async def main():
    if os.getenv("XLOP_EMPTY_BROWSER_FIXTURE") != "1":
        raise RuntimeError("Explicit disposable fixture required")
    store = PostgresStore(os.environ["DATABASE_URL"])
    async with await store.connect() as conn:
        profile = await (await conn.execute("""
            SELECT p.world_id,p.id,c.id,c.name
              FROM xlop_profile p JOIN xlop_companion c ON c.owner_id=p.id
             WHERE p.world_id=%s AND p.username LIKE 'fixture_%%'
               AND (SELECT count(*) FROM xlop_profile)=1
               AND (SELECT count(*) FROM xlop_genesis_config)=1
               AND EXISTS (SELECT 1 FROM xlop_genesis_config WHERE world_id=p.world_id AND seed='fixture')
        """, (FIXTURE,))).fetchone()
        if not profile:
            raise RuntimeError("Not the disposable signed migration fixture")
    wid, profile_id, actor_id, actor_name = profile
    identity = IdentityService(store, frozenset())
    await identity.initialize("gemma-village")
    engine = Infinite(hashlib.sha256(f"{wid}:fixture".encode()).hexdigest())
    state = InfiniteState(store, identity, engine)
    await state.initialize()
    region = engine.region_at(14, -1)
    assert region is not None
    builder = Builder(Civilization(state), None)
    async with await store.connect() as conn:
        row = await (await conn.execute(
            "SELECT dna FROM xlop_civ_settlement WHERE world_id=%s AND region_id=%s",
            (wid, region.id))).fetchone()
        if not row:
            raise RuntimeError("Pinned northern settlement was not generated as expected")
        plan = row[0]
        plot = await anext(builder._plots(conn, region.id, plan, {(14, -1)}))
        picked = await (await conn.execute("""
            UPDATE xlop_civ_object SET owner_id=%s WHERE world_id=%s AND id=(
                SELECT id FROM xlop_civ_object WHERE world_id=%s AND region_id=%s AND owner_id IS NULL
                ORDER BY id LIMIT 1
            ) RETURNING id
        """, (profile_id, wid, wid, region.id))).fetchone()
        assert picked, "Pinned settlement must contain a test item"
        await conn.execute("""
            INSERT INTO xlop_civ_construction(world_id,region_id,id,actor_id,actor_name,place,kind,x,y)
            VALUES (%s,%s,%s,%s,%s,%s,'well',%s,%s)
        """, (wid, region.id, uuid.uuid5(wid, "fixture-echo-well"), actor_id, actor_name,
              plan["name"], *plot))
    print("Signed migration fixture: one synthetic inventory item and one valid construction")


if __name__ == "__main__":
    asyncio.run(main())
