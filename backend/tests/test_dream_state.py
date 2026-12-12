"""One real canonical Dream, separated from synthetic authoring and profiles."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace

import psycopg
import pytest

from test_dream_blueprint import BLUEPRINT
from test_genesis_state import prepare, human
from test_identity import database
from world.dream_blueprint import SITE_KINDS
from world.dream_land import (DOOR, EXIT, ROYAL_ROAD, SLOTS, TERRACE, WALK, _road_cells,
                              candidates, compile_land, footprint, reachable)
from world.dream_state import DreamProgress, DreamState, raster_digest
from world.genesis_state import GenesisState
from world.infinite import Infinite
from world.infinite_state import InfiniteState
from world.storage import Player

SEED = "a"*64


def test_compiler_closed_open_return_and_author_driven_variation():
    land = compile_land(BLUEPRINT,-64,-64,SEED)
    assert land == compile_land(BLUEPRINT,-64,-64,SEED)
    assert len(land.tiles)==64 and all(len(r)==64 for r in land.tiles)
    assert set(SLOTS.values()) <= reachable(land.tiles,EXIT,DOOR)
    assert land.finale not in reachable(land.tiles,EXIT,DOOR)
    assert EXIT in reachable(land.tiles,land.finale)
    variant = deepcopy(BLUEPRINT)
    variant["sites"][0]["kind"] = "courtyard"
    variant["order"].reverse()
    other = compile_land(variant,-64,-64,SEED)
    assert other.tiles != land.tiles and other.plan["order"] != land.plan["order"]
    assert other.finale not in reachable(other.tiles,EXIT,DOOR)
    assert not footprint(Infinite("chart"),0,0)
    assert not footprint(Infinite("chart"),-32,0)  # includes a canonical gate/core
    assert not footprint(Infinite("chart"),-128,-128)  # outside operational radius
    assert all(footprint(Infinite("chart"),*p) for p in candidates(Infinite("chart"),SEED))


def test_dream_atomic_quota_no_overlap_restart_and_private_progress(database):
    store,_ = database
    async def verify():
        identity = await prepare(store)
        await GenesisState(store,identity).initialize("fixture")
        engine = Infinite("dream-fixture")
        infinite = InfiniteState(store,identity,engine,region_cap=5)
        await infinite.initialize()
        first_candidate = candidates(engine,SEED)[0]
        reserved_already = footprint(engine,*first_candidate)[0]
        await infinite.ensure(reserved_already)
        preceding = engine.chunk_at(reserved_already.x,reserved_already.y).public()
        dream = DreamState(infinite)
        await dream.initialize()
        assert dream.land is None
        # Invalid provider data doesn't reserve or publish any cell.
        with pytest.raises(ValueError):
            await dream.publish({**BLUEPRINT,"order":["west"]*3},SEED,"ollama")
        async with await store.connect() as conn:
            assert await (await conn.execute("SELECT count(*) FROM xlop_infinite_region")).fetchone() == (1,)
        # Inject a disposable test-only write failure: no half publication.
        async with await store.connect() as conn:
            await conn.execute("""
                ALTER TABLE xlop_infinite_region ADD CONSTRAINT simulated_failure
                CHECK (name IS NULL)
            """)
        with pytest.raises(psycopg.errors.CheckViolation):
            await dream.publish(BLUEPRINT,SEED,"ollama")
        async with await store.connect() as conn:
            assert await (await conn.execute("SELECT count(*) FROM xlop_dream")).fetchone() == (0,)
            assert await (await conn.execute("SELECT count(*) FROM xlop_infinite_region")).fetchone() == (1,)
            await conn.execute("ALTER TABLE xlop_infinite_region DROP CONSTRAINT simulated_failure")
            one,two = await human(conn,identity.world_id),await human(conn,identity.world_id)
        result = await asyncio.gather(dream.publish(BLUEPRINT,SEED,"ollama"),
                                      dream.publish(BLUEPRINT,SEED,"ollama"))
        assert sorted(result)==[False,True]
        land = dream.land
        assert (land.x,land.y)!=first_candidate
        assert engine.chunk_at(reserved_already.x,reserved_already.y).public()==preceding
        assert await infinite.at_capacity()
        a,b = [Player(who,"Fixture",*land.exit,"human") for who in (one,two)]
        assert await dream.save(a,DreamProgress(1))==DreamProgress(1)
        assert await dream.progress(b)==DreamProgress()
        assert await dream.save(a,DreamProgress(7,True,True))==DreamProgress(7,True,True)
        view = dream.packet(SimpleNamespace(player=b,dream_progress=await dream.progress(b)))
        assert view["resolved"] and not view["open"] and view["clues"]==[]
        assert "order" not in repr(view) and "ending" not in view
        assert await infinite.move_position(a.id,a.kind,*land.exit)
        again = InfiniteState(store,identity,Infinite("dream-fixture"),region_cap=5)
        await again.initialize()
        loaded = DreamState(again)
        await loaded.initialize()
        assert loaded.resolved and raster_digest(loaded.land)==raster_digest(land)
        assert await loaded.progress(a)==DreamProgress(7,True,True)
        assert await loaded.progress(b)==DreamProgress()
        assert await again.get_position(a.id,a.kind)==land.exit
        assert engine.chunk_at(*land.exit).public()==again.engine.chunk_at(*land.exit).public()

    asyncio.run(verify())


def test_background_generation_dedupe_does_not_hold_game_lock(database,monkeypatch):
    store,_ = database
    async def verify():
        identity = await prepare(store)
        await GenesisState(store,identity).initialize("fixture")
        engine = Infinite("dream-fixture")
        infinite = InfiniteState(store,identity,engine)
        await infinite.initialize()
        first,second = DreamState(infinite),DreamState(infinite)
        await first.initialize()
        await second.initialize()
        first.author_url = second.author_url = "http://127.0.0.1:19050"
        started,release = asyncio.Event(),asyncio.Event()
        calls = 0

        async def pretend(*_args):
            nonlocal calls
            calls += 1
            started.set()
            await release.wait()
            return BLUEPRINT,{"calls":1,"model":"fixture","wall_seconds":0}

        monkeypatch.setattr("world.dream_state.author_with_metrics",pretend)
        hub = SimpleNamespace(lock=asyncio.Lock(),companions={},connected={})
        job = asyncio.create_task(first.prepare_once(hub))
        await asyncio.wait_for(started.wait(),3)
        await asyncio.wait_for(second.prepare_once(hub),3)
        # Ordinary terrain creation can acquire both the world lock and its
        # own transaction while the local author is blocked on inference.
        async with asyncio.timeout(3):
            async with hub.lock:
                west = engine.region_at(-1,11)
                assert await infinite.ensure(west) is not None
        assert calls==1 and first.land is None and not job.done()
        release.set()
        await asyncio.wait_for(job,3)
        assert first.land and engine.chunk_at(-1,11)
        assert engine.committed_count==5

    monkeypatch.delenv("WORLD_DNA_OLLAMA_URL",raising=False)
    asyncio.run(verify())


def test_modular_castle_relief_preserves_pinned_a1_raster_and_every_walkable_edge():
    old = compile_land(BLUEPRINT,-64,-64,SEED)
    assert raster_digest(old)=="189bdd60f2c2d767f1090e594518b9a4664429e7f5dafa191ef240c4fe502b1b"
    assert old.plan==BLUEPRINT and old.style=="spire"
    assert old.heights[EXIT[1]][EXIT[0]]=="0"
    assert old.heights[DOOR[1]][DOOR[0]]=="9"
    assert len(set(row[31] for row in old.heights[38:57]))>=8
    for style in ("citadel","spire","bastion"):
        v = compile_land({**BLUEPRINT,"castle":{"version":1,"style":style}},-64,-64,SEED)
        assert v.tiles==old.tiles and v.plan==old.plan and v.finale==old.finale
        assert v.style==style and len(v.heights)==64 and all(len(row)==64 for row in v.heights)
        # Stronger than checking one path; every old movement edge survives.
        for y in range(64):
            for x in range(64):
                h = int(v.heights[y][x])
                assert 0<=h<=9
                if x:
                    assert abs(h-int(v.heights[y][x-1]))<=1
                if y:
                    assert abs(h-int(v.heights[y-1][x]))<=1
        assert reachable(v.tiles,EXIT,DOOR)==reachable(old.tiles,EXIT,DOOR)


@pytest.mark.parametrize("kind", SITE_KINDS)
def test_royal_road_climbs_from_original_spawn_across_each_witness_layout(kind):
    plan = deepcopy(BLUEPRINT)
    south = next(site for site in plan["sites"] if site["slot"] == "south")
    south["kind"] = kind
    cells = _road_cells()
    assert cells[:3] == [EXIT,(31,55),(31,54)]
    assert cells[-1] == DOOR
    assert len(ROYAL_ROAD) >= 9 and len(set(cells)) == len(cells) >= 32
    assert all(abs(a-c)+abs(b-d) == 1 for (a,b),(c,d) in zip(cells,cells[1:]))
    for style, terrace in TERRACE.items():
        land = compile_land({**plan,"castle":{"version":1,"style":style}},-64,32,SEED)
        outside = reachable(land.tiles,EXIT,DOOR)
        assert set(cells[:-1]) <= outside and set(SLOTS.values()) <= outside
        assert land.finale not in outside and land.finale in reachable(land.tiles,DOOR)
        assert all(land.tiles[y][x] in WALK for x,y in cells)
        elevations = [int(land.heights[y][x]) for x,y in cells]
        assert elevations[0] == 0 and elevations[2] == 1 and elevations[-1] == terrace
        assert all(b-a in (0,1) for a,b in zip(elevations,elevations[1:]))
        # Flanking shoulders retain broad terraces, independent of style.
        for x in (16,47):
            assert [int(land.heights[y][x]) for y in (38,42,47)] == [terrace,terrace-2,terrace-4]


def test_opt_in_architectural_metadata_streams_after_restart_without_changing_blueprint(database):
    store,_ = database
    async def verify():
        identity = await prepare(store)
        await GenesisState(store,identity).initialize("fixture")
        infinite = InfiniteState(store,identity,Infinite("castle-fixture"))
        await infinite.initialize()
        dream = DreamState(infinite)
        await dream.initialize()
        design = {"version":1,"style":"bastion"}
        assert await dream.publish({**BLUEPRINT,"castle":design},SEED,"operator_blueprint")
        async with await store.connect() as conn:
            row = await (await conn.execute("SELECT blueprint,author_metrics FROM xlop_dream")).fetchone()
        assert row[0]==BLUEPRINT and row[1]=={"castle":design}
        visitor = Player("fixture-id","Fixture",*dream.land.exit,"human")
        view = dream.packet(SimpleNamespace(player=visitor,dream_progress=DreamProgress()))
        assert view["castle"]==design
        away = Player("fixture-id","Fixture",13,10,"human")
        assert "castle" not in dream.packet(SimpleNamespace(player=away,dream_progress=DreamProgress()))
        old = infinite.engine.chunk_at(*dream.land.exit).public()
        assert "heights" in old and all(len(row)==8 for row in old["heights"])
        again = InfiniteState(store,identity,Infinite("castle-fixture"))
        await again.initialize()
        reloaded = DreamState(again)
        await reloaded.initialize()
        assert reloaded.land==dream.land
        assert again.engine.chunk_at(*dream.land.exit).public()==old

    asyncio.run(verify())


def test_castle_stream_crosses_only_its_own_seams_with_bounded_mesh_packets():
    from world.infinite_presence import InfinitePresence
    engine = Infinite("castle-test")
    origin = candidates(engine,SEED)[0]
    land = compile_land(BLUEPRINT,*origin,SEED)
    for region in footprint(engine,*origin):
        engine.commit(region,engine.prepare(region,None))
    engine.install_dream(land)
    state = SimpleNamespace(engine=engine)
    stream = InfinitePresence(state,SimpleNamespace(world=SimpleNamespace(infinite=engine)))
    sent = []
    p = Player("x","Fixture",*land.point((31,31)),"human")
    peer = SimpleNamespace(infinite=True,dream=True,player=p,infinite_chunks={},send=sent.append)
    stream.sync(peer)
    assert len(sent)==9 and len({m["region"]["regionId"] for m in sent})==4
    assert all(land.inside(m["region"]["x"],m["region"]["y"]) for m in sent)
    assert all(len(m["region"]["heights"])==8 for m in sent)
    stream.sync(peer)
    assert len(sent)==9  # no unchanged packets on stream sync


def test_combat_opt_in_migration_preserves_existing_story_and_private_claim(database,monkeypatch):
    from world.combat_engine import FULL_MASK
    from world.dream_combat import CombatEncounter
    store,_=database

    async def verify():
        identity=await prepare(store)
        await GenesisState(store,identity).initialize("fixture")
        infinite=InfiniteState(store,identity,Infinite("combat-save"))
        await infinite.initialize()
        monkeypatch.setenv("WORLD_DREAM_COMBAT","0")
        original=DreamState(infinite)
        await original.initialize()
        assert await original.publish(BLUEPRINT,SEED,"operator_blueprint")
        async with await store.connect() as conn:
            a,b=[Player(await human(conn,identity.world_id),"Fixture",*original.land.exit,"human") for _ in range(2)]
        await original.save(a,DreamProgress(7,True,True))
        await original.save(b,DreamProgress(3,False,False))

        monkeypatch.setenv("WORLD_DREAM_COMBAT","1")
        royal=DreamState(infinite)
        await royal.initialize()
        assert raster_digest(original.land)==raster_digest(royal.land)
        assert await royal.combat_progress(a)==(0,False)
        partial=CombatEncounter(royal.land,defeated=1022)
        assert partial.kills==9 and not partial.claim(*partial.chest)
        assert await royal.save_combat(a,partial)
        assert not await royal.save_combat(b,partial)
        assert await royal.combat_progress(b)==(0,False)
        # Re-running setup or rolling back to the old flag has no side effects.
        royal=DreamState(infinite)
        await royal.initialize()
        defeated, claimed=await royal.combat_progress(a)
        assert (defeated,claimed)==(1022,False)
        protected=CombatEncounter(royal.land,claimed=claimed,defeated=defeated)
        assert [enemy.id for enemy in protected.enemies]==[1] and not protected.claim(*protected.chest)
        assert await royal.progress(a)==DreamProgress(7,True,True)
        assert await royal.progress(b)==DreamProgress(3,False,False)
        final=CombatEncounter(royal.land,defeated=FULL_MASK)
        assert final.claim(*final.chest)
        assert await royal.save_combat(a,final)
        assert await royal.save_combat(a,final)
        assert not await royal.save_combat(a,partial)   # monotonic even for stale writers
        restored=DreamState(infinite)
        await restored.initialize()
        assert await restored.combat_progress(a)==(FULL_MASK,True)
        assert await restored.combat_progress(b)==(0,False)
        assert await restored.progress(a)==DreamProgress(7,True,True)

    asyncio.run(verify())


def test_training_is_private_and_never_writes_combat_progress(database,monkeypatch):
    from world.app import Hub, Peer
    from world.combat_engine import FULL_MASK
    from world.dream_combat import CombatEncounter
    store,_=database

    async def verify():
        identity=await prepare(store)
        await GenesisState(store,identity).initialize("fixture")
        infinite=InfiniteState(store,identity,Infinite("training"))
        await infinite.initialize()
        monkeypatch.setenv("WORLD_DREAM_COMBAT","1")
        monkeypatch.setenv("WORLD_COMBAT_ENGINE","1")
        dream=DreamState(infinite)
        await dream.initialize()
        assert await dream.publish(BLUEPRINT,SEED,"operator_blueprint")
        center=dream.land.point((31,35))
        async with await store.connect() as conn:
            a,b=[Player(await human(conn,identity.world_id),"Fixture",*center,"human") for _ in range(2)]
        finished, opened = DreamProgress(7,True,True), DreamProgress(7,True,False)
        await dream.save(a,finished)
        await dream.save(b,opened)
        original=CombatEncounter(dream.land,defeated=FULL_MASK)
        assert original.claim(*original.chest)
        assert await dream.save_combat(a,original)
        t=[0.]
        hub=Hub(None,store,lambda:t[0],dream=dream)
        flags=dict(dream=True,dream_combat=True,combat_engine=True,combat_training=True)
        pa,pb=Peer(player=a,dream_progress=finished,**flags),Peer(player=b,dream_progress=opened,**flags)
        await hub.sync_combat(pa)
        await hub.sync_combat(pb)
        assert pa.messages.get_nowait()["training"]=="ready"
        assert "training" not in pb.messages.get_nowait()
        start={"type":"dream_training_start","confirmed":True}
        await hub.dispatch(pb,start)
        assert pb.messages.get_nowait()["code"]=="dream_combat_training"
        await hub.dispatch(pa,{"type":"dream_training_start","confirmed":False})
        assert pa.messages.get_nowait()["code"]=="dream_combat_training"
        assert pa.training is None
        await hub.dispatch(pa,start)
        encounter=pa.training
        assert pa.messages.get_nowait()["training"]=="active"
        assert pb.messages.empty() and pb.training is None

        # Use the normal combat dispatch for all defeats and the denied claim.
        for enemy in tuple(encounter.enemies):
            enemy.pos=center
            for _ in range(2):
                t[0]+=1.
                await hub.dispatch(pa,{"type":"dream_strike"})
                last=pa.messages.get_nowait()
        assert last["training"]=="complete" and last["kills"]==10
        assert pa not in hub.combat_active
        await hub.dispatch(pa,{"type":"dream_claim"})
        assert pa.messages.get_nowait()["code"]=="dream_combat_training"
        assert await dream.combat_progress(a)==(FULL_MASK,True)
        await hub.dispatch(pa,start)
        again=pa.training
        assert again is not encounter and again.kills==0
        pa.messages.get_nowait()
        await hub.dispatch(pa,start)
        assert pa.training is again and pa.messages.empty()
        await hub.dispatch(pa,{"type":"dream_training_stop"})
        assert pa.messages.get_nowait()["training"]=="ready"
        assert pa.training is None and pa.combat.claimed and pa.combat.kills==10

        await hub.dispatch(pa,start)
        pa.messages.get_nowait()
        pa.player=Player(a.id,a.nickname,*dream.land.exit,a.kind)
        await hub.sync_combat(pa)
        assert pa.messages.get_nowait()["type"]=="dream_combat_idle"
        assert pa.training is None and pa.combat is None and pa not in hub.combat_active
        await hub.dispatch(pa,start)
        assert pa.messages.get_nowait()["code"]=="dream_combat_training"
        assert pb.messages.empty()
        after=DreamState(infinite)
        await after.initialize()
        assert await after.progress(a)==finished and await after.progress(b)==opened
        assert await after.combat_progress(a)==(FULL_MASK,True)
        assert await after.combat_progress(b)==(0,False)
        assert raster_digest(after.land)==raster_digest(dream.land)
        legacy=Peer(player=a,dream_progress=finished,combat_engine=True,dream=True,dream_combat=True)
        await hub.sync_combat(legacy)
        assert "training" not in legacy.messages.get_nowait()

    asyncio.run(verify())
