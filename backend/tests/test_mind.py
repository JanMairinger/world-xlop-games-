"""Simulated motives are bounded, clock-driven and committed with real outcomes."""
import asyncio
from dataclasses import replace
import time

from fastapi.testclient import TestClient

from test_identity import HEADERS, database, register
from world.app import create_app
from world.mind import Event, Mind, MindStore, UNIT, elapsed_ms, evolve


def test_elapsed_and_actual_activity_change_all_five_drives():
    t = 5000
    initial = Mind()
    assert initial.scores() == {"curiosity": 50, "creativity": 35, "social": 25, "safety": 20, "fatigue": 10}
    aged = evolve(initial, elapsed_ms(0, 60), t)
    assert aged.scores() == {"curiosity": 52, "creativity": 36, "social": 26, "safety": 16, "fatigue": 10}
    moved = evolve(aged, 5100, t, event=Event("move", "cycle:step:1"))
    new = evolve(moved, 0, t, event=Event("visit", "cycle:visit", "north"))
    again = evolve(new, 0, t, event=Event("visit", "next:visit", "north"))
    assert new.scores()["curiosity"] == moved.scores()["curiosity"] - 16
    assert again.scores()["curiosity"] == new.scores()["curiosity"] - 2
    assert moved.scores()["fatigue"] == aged.scores()["fatigue"] + 2
    blocked = evolve(again, 0, t, event=Event("blocked", "next:blocked"))
    assert blocked.scores()["safety"] == again.scores()["safety"] + 8
    story = evolve(blocked, 0, t, event=Event("legend", "next:legend"))
    assert story.scores()["creativity"] == blocked.scores()["creativity"] - 18
    social = evolve(story, 0, t, event=Event("dialogue", "private:reply"))
    assert social.scores()["social"] == story.scores()["social"] - 14
    assert evolve(social, 1000, t, event=Event("dialogue", "private:reply")) == social


def test_fatigue_recovers_only_during_chosen_active_rest_and_clamps():
    t = 5000
    tired = replace(Mind(), units=(0, 0, 0, 0, 75 * UNIT))
    assert evolve(tired, 45_000, t).scores()["fatigue"] == 75
    rest = evolve(tired, 0, t, event=Event("rest", "x:rest"), rest_until=t+45)
    assert rest.scores()["fatigue"] == 75
    mid = evolve(rest, 20_000, t+20)
    assert mid.scores()["fatigue"] == 67 and mid.rest_remaining == 25_000
    recovery = evolve(mid, 25_000, t+45)
    assert recovery.scores()["fatigue"] == 57 and recovery.rest_remaining == 0
    assert evolve(recovery, 60_000, t-200).scores()["fatigue"] == 57  # wall jump cannot create more rest
    assert evolve(rest, elapsed_ms(None, 10000), t+1000).scores()["fatigue"] == 75
    assert elapsed_ms(30, 20) == elapsed_ms(None, 20) == elapsed_ms(1, float("inf")) == 0
    assert elapsed_ms(20, 200_000) == 60_000
    m = Mind(units=(100*UNIT, 100*UNIT, 100*UNIT, 0, 0))
    assert evolve(m, 10**10, t).scores() == m.scores()


def test_bounded_memories_do_not_create_an_unbounded_event_log():
    m = Mind()
    for i in range(80):
        m = evolve(m, 2000, 5000 + i, event=Event("visit", f"cycle:{i}", f"place_{i}"))
    assert len(m.seen) == len(m.events) == 32
    assert m.last == "visit" and all(0 <= n <= 100 for n in m.scores().values())
    assert set(m.context()) == {"scores", "last"} and "place_" not in str(m.context())


def test_opt_in_and_concurrent_idempotent_db_updates_and_downgrade(database, monkeypatch):
    store, _ = database
    origins = frozenset({HEADERS["Origin"]})
    app = create_app(store=store, allowed_origins=origins)
    monkeypatch.delenv("WORLD_MIND_ENABLED", raising=False)
    with TestClient(app) as off:
        owner = register(off, "echo_mind_owner").json()["profile"]
        response = off.put("/api/v1/companion", headers=HEADERS, json={
            "name": "Gemma", "model": "gemma3:1b", "personality": "", "avatar": "moon",
            "paused": False, "sharing": True,
        })
        assert response.is_success
        actor = {"id": response.json()["companion"]["id"], "worldId": owner["worldId"]}
        assert "mind" not in off.get("/api/v1/companion", headers=HEADERS).json()["companion"]

    async def once():
        async def apply():
            async with await store.connect() as conn:
                return await MindStore().update(conn, actor, 0, time.time(), event=Event("build", "same:build"))
        a, b = await asyncio.gather(apply(), apply())
        assert a == b
        assert a.scores()["creativity"] == 11 and a.scores()["fatigue"] == 13

    monkeypatch.setenv("WORLD_MIND_ENABLED", "1")
    with TestClient(app) as on:
        assert on.get("/api/v1/companion", headers=HEADERS).status_code == 401
        asyncio.run(once())
    monkeypatch.delenv("WORLD_MIND_ENABLED")
    with TestClient(app):
        async def check():
            async with await store.connect() as conn:
                stored = await MindStore().read(conn, actor)
                assert stored.scores()["creativity"] == 11
        asyncio.run(check())
    monkeypatch.setenv("WORLD_MIND_ENABLED", "1")
    with TestClient(app):
        asyncio.run(check())
