"""Genesis overlays are tested against disposable PostgreSQL schemas."""
import asyncio
import uuid

import pytest

from test_identity import database, configure, ORIGIN
from world.genesis import Genesis
from world.genesis_state import GenesisState
from world.map_data import DEFAULT_WORLD_PATH, load_world


async def prepare(store):
    _, identity = configure(store)
    world = load_world(DEFAULT_WORLD_PATH)
    await store.initialize(world)
    await identity.initialize(world.id)
    from world.companions import CompanionService
    service = CompanionService(store, identity, frozenset({ORIGIN}), None, "Gemma Village")
    await service.initialize()
    return identity


async def human(conn, world_id):
    actor = str(uuid.uuid4())
    await conn.execute("""
        INSERT INTO xlop_profile(id,world_id,username,password_salt,password_hash,nickname)
        VALUES(%s,%s,%s,%s,%s,%s)
    """, (actor, world_id, actor[:12], b"0", b"1", "Fixture"))
    return actor


def test_genesis_namespace_pin_and_restart(database):
    store, _ = database

    async def verify():
        identity = await prepare(store)
        state = GenesisState(store, identity)
        assert await state.initialize("Lyria-34") == "Lyria-34"
        restarted = GenesisState(store, identity)
        assert await restarted.initialize() == "Lyria-34"
        assert await restarted.initialize("Lyria-34") == "Lyria-34"
        with pytest.raises(RuntimeError, match="conflicts"):
            await restarted.initialize("Lyria-35")
        with pytest.raises(ValueError, match="Invalid"):
            await restarted.initialize("../Lyria")
        async with await store.connect() as conn:
            await conn.execute("UPDATE xlop_genesis_config SET version=999")
        with pytest.raises(RuntimeError, match="explicit migration"):
            await restarted.initialize()
    asyncio.run(verify())


def test_genesis_scoped_atomic_visits_and_names(database):
    store, _ = database

    async def verify():
        identity = await prepare(store)
        state = GenesisState(store, identity)
        seed = await state.initialize("Aethel-13")
        assert len(seed) > 0
        region, next_region, *_ = [r.id for r in Genesis(seed).regions]
        other_world = str(uuid.uuid4())
        agent = str(uuid.uuid4())
        async with await store.connect() as conn:
            await conn.execute("""
                INSERT INTO xlop_world(id,definition) VALUES('fixture-peer','{}'::jsonb)
            """)
            await conn.execute("""
                INSERT INTO xlop_instance_identity(map_id,namespace_id) VALUES('fixture-peer',%s)
            """, (other_world,))
            one = await human(conn, identity.world_id)
            two = await human(conn, identity.world_id)
            outsider = await human(conn, other_world)
            await conn.execute("""
                INSERT INTO xlop_companion(id,owner_id,world_id,name,model,paused)
                VALUES(%s,%s,%s,'Gemma','fixture',false)
            """, (agent, one, identity.world_id))
        assert await state.discover(region, one, "guest") == {"discovered": False}
        assert await state.discover(region, outsider, "human") == {"discovered": False}
        assert await state.discover(region, agent, "human") == {"discovered": False}
        assert await state.discover("a" * 64, one, "human") == {"discovered": False}
        assert await state.annotate(region, one, "human", name="Lyria") is None
        found = await asyncio.gather(*(state.discover(region, one, "human") for _ in range(5)))
        assert all(item == {"discovered": True} for item in found)
        await state.discover(region, two, "human")
        await state.discover(region, agent, "ai")
        assert await state.annotate(region, outsider, "human", name="Lyria") is None
        assert await state.annotate(next_region, agent, "ai", name="Lyria") is None
        assert await state.annotate(region, agent, "ai", landmark="Lyria") is None
        assert await state.annotate(region, agent, "ai", name="Lyria") == {
            "discovered": True, "suggestedName": "Lyria",
        }
        with pytest.raises(ValueError, match="Invalid"):
            await state.annotate(region, one, "human", name="<img>")
        first, second = await asyncio.gather(
            state.annotate(region, one, "human", name="Brána", landmark="Stará studna"),
            state.annotate(region, two, "human", name="Mýtina"),
        )
        assert first["name"] == second["name"] in ("Brána", "Mýtina")
        async with await store.connect() as conn:
            assert await (await conn.execute("SELECT count(*) FROM xlop_genesis_visit")).fetchone() == (3,)
            await state.discover(next_region, two, "human", conn=conn)
            await conn.rollback()
        restarted = GenesisState(store, identity)
        assert await restarted.initialize() == seed
        assert await restarted.read(region) == {"discovered": True, "name": first["name"],
            "suggestedName": "Lyria", "landmark": "Stará studna"}
        assert await restarted.read(next_region) == {"discovered": False}
        from types import SimpleNamespace
        isolated = GenesisState(store, SimpleNamespace(world_id=other_world))
        assert await isolated.initialize(seed) == seed
        assert await isolated.read(region) == {"discovered": False}
    asyncio.run(verify())
