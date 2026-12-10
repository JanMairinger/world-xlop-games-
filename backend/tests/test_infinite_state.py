"""Infinite Genesis state tests require isolated PostgreSQL 17."""
import asyncio
from types import SimpleNamespace
import uuid

import pytest

from test_genesis_state import prepare, human
from test_identity import database
from world.genesis_state import GenesisState
from world.infinite import Infinite
from world.infinite_state import InfiniteState
from world.storage import Player


def test_signed_positions_keep_legacy_restore_landing_and_allow_return(database):
    store, _ = database

    async def verify():
        identity = await prepare(store)
        await GenesisState(store, identity).initialize("lumiflora-legacy")
        engine = Infinite("state-test")
        state = InfiniteState(store, identity, engine)
        await state.initialize()
        west = engine.region_at(-1, 11)
        assert await state.ensure(west) == engine.fallback(west)
        async with await store.connect() as conn:
            profile = await human(conn, identity.world_id)
            await conn.execute("UPDATE xlop_profile SET x=1,y=11 WHERE id=%s", (profile,))
        visitor = Player(str(uuid.uuid4()), "Fixture guest", 1, 11)
        await store.create_player("gemma-village", "9" * 64, visitor)
        assert await state.get_position(profile, "human") is None
        assert await state.move_position(profile, "human", -1, 11)
        assert await state.move_position(visitor.id, "guest", -1, 11)
        assert not await state.move_position(profile, "guest", -1, 11)
        assert not await state.move_position(visitor.id, "human", -1, 11)
        assert not await state.move_position(profile, "human", -1_000_000, 11)
        assert not await state.move_position(profile, "human", True, 11)
        assert await identity.position(profile, (14, 14)) == (1, 11)
        assert await store.load_player("gemma-village", "9" * 64) == visitor
        restarted = InfiniteState(store, identity, Infinite("state-test"))
        await restarted.initialize()
        assert await restarted.get_position(profile, "human") == (-1, 11)
        assert await restarted.get_position(visitor.id, "guest") == (-1, 11)
        assert await restarted.move_position(profile, "human", 3, 11)
        assert await restarted.move_position(visitor.id, "guest", 5, 11)
        assert await restarted.get_position(profile, "human") is None
        assert await restarted.get_position(visitor.id, "guest") is None
        assert await identity.position(profile, (14, 14)) == (3, 11)
        guest = await store.load_player("gemma-village", "9" * 64)
        assert (guest.x, guest.y) == (5, 11)
        assert await GenesisState(store, identity).initialize() == "lumiflora-legacy"

    asyncio.run(verify())


def test_discovery_and_first_name_require_verified_current_human_position(database):
    store, _ = database

    async def verify():
        identity = await prepare(store)
        await GenesisState(store, identity).initialize("fixture")
        engine = Infinite("state-test")
        state = InfiniteState(store, identity, engine)
        await state.initialize()
        west = engine.region_at(-1, 11)
        await state.ensure(west)
        second_world = str(uuid.uuid4())
        async with await store.connect() as conn:
            await conn.execute("INSERT INTO xlop_world(id,definition) VALUES('fixture-peer','{}'::jsonb)")
            await conn.execute("""
                INSERT INTO xlop_instance_identity(map_id,namespace_id) VALUES('fixture-peer',%s)
            """, (second_world,))
            first = await human(conn, identity.world_id)
            second = await human(conn, identity.world_id)
            outsider = await human(conn, second_world)
        assert not await state.move_position(outsider, "human", -1, 11)
        assert not (await state.record(west, outsider, "human"))["discovered"]
        assert not (await state.record(west, first, "human"))["discovered"]
        assert not (await state.record(west, first, "guest"))["discovered"]
        assert await state.discovered() == []
        assert await state.move_position(first, "human", -1, 11)
        assert await state.move_position(second, "human", -1, 11)
        assert await state.name(west, first, "Bez návštěvy") is None
        rows = await asyncio.gather(state.record(west, first, "human"),
                                   state.record(west, second, "human"),
                                   state.record(west, second, "human"))
        assert all(r["discovered"] for r in rows)
        names = await asyncio.gather(state.name(west, first, "Za vesnicí"),
                                     state.name(west, second, "Lyria"))
        assert sum(name is not None for name in names) == 1
        assert not await state.name(west, outsider, "Neprojde")
        outlines = await state.discovered()
        assert len(outlines) == 1
        assert outlines[0]["id"] == west.id and outlines[0]["version"] == 3
        assert outlines[0]["name"] in ("Za vesnicí", "Lyria") and "tiles" not in outlines[0]
        async with await store.connect() as conn:
            visits, = await (await conn.execute("SELECT count(*) FROM xlop_infinite_visit")).fetchone()
            kinds = await (await conn.execute("SELECT kind FROM xlop_infinite_event ORDER BY kind")).fetchall()
        assert visits == 2 and kinds == [("discovery",), ("name",)]

    asyncio.run(verify())


def test_lazy_concurrent_single_flight_and_world_quota_persist(database):
    store, _ = database

    async def verify():
        identity = await prepare(store)
        await GenesisState(store, identity).initialize("fixture")
        engine = Infinite("state-test")
        calls = 0
        start, release = asyncio.Event(), asyncio.Event()

        async def provider(region):
            nonlocal calls
            calls += 1
            start.set()
            await release.wait()
            return {"invalid": "use deterministic fallback"}

        state = InfiniteState(store, identity, engine, provider, region_cap=2)
        await state.initialize()
        west = engine.region_at(-1, 11)
        east = engine.region_at(128, 60)
        south = engine.region_at(76, 64)
        assert engine.dna(west) is None
        first = asyncio.create_task(state.ensure(west))
        await asyncio.wait_for(start.wait(), 2)
        same = asyncio.create_task(state.ensure(west))
        fallback = await state.ensure(east)
        assert fallback == engine.fallback(east) and calls == 1
        release.set()
        assert await first == await same == engine.fallback(west)
        assert await state.ensure(south) is None and not state.can_prepare(south)
        assert not await state.discovered()
        with pytest.raises(ValueError):
            await state.ensure(SimpleNamespace(x=14, y=11))
        restarted = InfiniteState(store, identity, Infinite("state-test"), region_cap=2)
        await restarted.initialize()
        assert await restarted.ensure(east) == fallback
        assert await restarted.ensure(south) is None
        assert restarted.engine.chunk_at(128, 60).public() == engine.chunk_at(128, 60).public()
        with pytest.raises(RuntimeError, match="quota"):
            await InfiniteState(store, identity, Infinite("state-test"), region_cap=1).initialize()

    asyncio.run(verify())
