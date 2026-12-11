"""Server-owned hysteresis without extra inference, forced writes, or offline credit."""
import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from test_identity import HEADERS, database, register
from world.app import create_app
from world import life as life_module, planner
from world.life import Life, LifeState, LifeTurn
from world.map_data import DEFAULT_WORLD_PATH, load_world
from world.mind import Mind, MindStore, UNIT, elapsed_ms, evolve


ACTOR = {"id": "test"}
VALUES = {"x": 14, "y": 15, "occupied": ()}


def needs(fatigue, **values):
    return Mind(units=(50*UNIT, 35*UNIT, 25*UNIT, 20*UNIT, fatigue*UNIT), **values)


def fixture(monkeypatch, *, scheduled=True):
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(life_module, "time", SimpleNamespace(time=lambda: clock.now, monotonic=lambda: clock.now))
    sim = Life(None, None, AsyncMock(), None)
    sim.world = load_world(DEFAULT_WORLD_PATH)
    sim.lifecycle = scheduled
    chronicle = []

    async def save(actor, state, *, kinds=(), place=None, mind_event=None, mind_changes=None, chronicle_cycle=None):
        chronicle.extend((stamp, chronicle_cycle or state.cycle) for stamp in kinds)
        if state.mind_clock is not None:
            state.mind = evolve(state.mind, elapsed_ms(state.mind_clock, clock.now), clock.now,
                                event=mind_event, **(mind_changes or {}))
            state.mind_clock = clock.now

    monkeypatch.setattr(sim, "save", save)
    return sim, clock, chronicle


def test_threshold_hysteresis_keeps_route_and_runs_no_model_during_rest(monkeypatch):
    sim, clock, chronicle = fixture(monkeypatch)
    state = LifeState(14, 15, mind=needs(69), mind_clock=100)
    offered, delay = asyncio.run(sim.tick(ACTOR, state, VALUES))
    assert delay == 0 and {c["id"] for c in offered.context["choices"]} == {
        "sign", "north_path", "south_path", "pond", "east_clearing"}
    assert asyncio.run(sim.finish(ACTOR, state, offered, {"type": "goal", "goal_id": "rest"}, VALUES)) == (
        "rejected", "invalid")
    assert asyncio.run(sim.finish(ACTOR, state, offered, {"type": "goal", "goal_id": "wait"}, VALUES)) == (
        "rejected", "invalid")
    assert asyncio.run(sim.finish(ACTOR, state, offered, {"type": "goal", "goal_id": "sign"}, VALUES)) == (
        "applied", "applied")
    assert not chronicle
    sim.release(ACTOR)
    clock.now = 105.0
    state.mind = needs(70)
    for t, fatigue in [(105, 70), (125, 70), (150, 52), (195, 34)]:
        clock.now = t
        turn, delay = asyncio.run(sim.tick(ACTOR, state, VALUES))
        assert turn is None and delay > 0 and state.mind.recovering
        assert state.mind.scores()["fatigue"] == fatigue and state.goal == "sign"
    clock.now = 240
    assert asyncio.run(sim._recover(ACTOR, state, clock.now)) is None
    assert state.mind.scores()["fatigue"] == 16 and state.goal == "sign"
    assert not state.mind.recovering and state.mind.rest_until == 0
    assert len(chronicle) == 1 and chronicle[0][0] == "rest" and chronicle[0][1] != state.cycle
    assert len(sim.inference) == 1


def test_restart_or_pause_does_not_count_down_offline_and_threshold_20_21(monkeypatch):
    sim, clock, chronicle = fixture(monkeypatch)
    clock.now = 1000
    # Reconnect with an expired rest window: no overlap with the new clock.
    state = LifeState(mind=needs(21, recovering=True, rest_until=145, rest_remaining=45_000), mind_clock=1000)
    assert asyncio.run(sim._recover(ACTOR, state, clock.now)) == 30
    assert state.mind.scores()["fatigue"] == 21 and state.mind.rest_until == 1045
    assert state.mind.recovering and not chronicle
    # Turning autonomy off clears the current rest window, retaining the phase.
    paused = evolve(state.mind, 0, clock.now, rest_until=0)
    state.mind, state.mind_clock = paused, None
    clock.now = 2000
    assert asyncio.run(sim._recover(ACTOR, state, clock.now)) is None
    assert state.mind == paused
    state.mind_clock, state.mind = 2000, needs(20, recovering=True)
    assert asyncio.run(sim._recover(ACTOR, state, clock.now)) is None
    assert not state.mind.recovering and not chronicle


def test_no_route_is_technical_wait_no_fabricated_rest_or_budget_use(monkeypatch):
    sim, clock, chronicle = fixture(monkeypatch)
    monkeypatch.setattr(planner, "choices", lambda *args: (planner.REST,))
    state = LifeState(mind=needs(69), mind_clock=100)
    assert asyncio.run(sim.tick(ACTOR, state, VALUES)) == (None, 30)
    assert state.waiting and not sim.inference and not chronicle and state.ready == 130
    clock.now = 110
    assert asyncio.run(sim.tick(ACTOR, state, VALUES)) == (None, 20)
    old = LifeState(mind=needs(69), mind_clock=None)
    assert asyncio.run(sim.tick(ACTOR, old, VALUES)) == (None, 30)
    assert not sim.inference and not chronicle


def test_legacy_and_opt_out_still_offer_rest_and_no_policy_recovery(monkeypatch):
    sim, _, _ = fixture(monkeypatch, scheduled=False)
    state = LifeState(mind=needs(90), mind_clock=100)
    offer, _ = asyncio.run(sim.tick(ACTOR, state, VALUES))
    assert offer is not None and {"rest", "wait"} <= {c["id"] for c in offer.context["choices"]}
    assert "mind" in offer.context
    sim.release(ACTOR)
    sim.lifecycle = True
    legacy = LifeState(mind=None, mind_clock=None)
    older, _ = asyncio.run(sim.tick(ACTOR, legacy, VALUES))
    assert older is not None and "mind" not in older.context
    assert "rest" in {c["id"] for c in older.context["choices"]}


def test_model_failure_leaves_retry_slot_and_no_rest(monkeypatch):
    sim, clock, chronicle = fixture(monkeypatch)
    state = LifeState(mind=needs(0), mind_clock=100)
    turn, _ = asyncio.run(sim.tick(ACTOR, state, VALUES))
    assert asyncio.run(sim.finish(ACTOR, state, turn, {"type": "idle"}, VALUES)) == ("idle", "idle")
    sim.note_result(state, turn, "idle")
    sim.release(ACTOR)
    clock.now = 110
    assert asyncio.run(sim.tick(ACTOR, state, VALUES)) == (None, 20)
    assert state.waiting and len(sim.inference) == 1 and not chronicle


def test_postgres_additive_migration_restart_and_rollback_preserve_needs(database, monkeypatch):
    store, _ = database
    origins = frozenset({HEADERS["Origin"]})
    monkeypatch.setenv("WORLD_MIND_ENABLED", "1")
    app = create_app(store=store, allowed_origins=origins)
    with TestClient(app) as client:
        owner = register(client, "echo_life_owner").json()["profile"]
        response = client.put("/api/v1/companion", headers=HEADERS, json={
            "name": "Gemma", "model": "gemma3:1b", "personality": "", "avatar": "moon",
            "paused": False, "sharing": True})
        assert response.is_success
        actor = {"id": response.json()["companion"]["id"], "worldId": owner["worldId"]}

        async def old():
            async with await store.connect() as conn:
                await MindStore().update(conn, actor, 0, 100, rest_until=145)
                await conn.execute("ALTER TABLE xlop_mind_state DROP COLUMN recovering")
        asyncio.run(old())
    monkeypatch.setenv("WORLD_MIND_LIFECYCLE", "1")
    with TestClient(app):
        async def record():
            async with await store.connect() as conn:
                saved = await MindStore().read(conn, actor)
                assert saved.rest_until == 145 and not saved.recovering
                return await MindStore().update(conn, actor, 0, 100, recovering=True)
        persisted = asyncio.run(record())

    async def read():
        async with await store.connect() as conn:
            return await MindStore().read(conn, actor)

    with TestClient(app):
        assert asyncio.run(read()) == persisted
    monkeypatch.delenv("WORLD_MIND_LIFECYCLE")
    with TestClient(app):
        assert asyncio.run(read()) == persisted
