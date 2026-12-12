"""The same engine can run a different arena without a Dream map."""
from world.combat_engine import ArenaMap, CombatArena


def test_new_arena_has_its_own_geometry_and_reward_threshold():
    space = {(x,0) for x in range(7)} - {(3,0)}
    arena = ArenaMap(space.__contains__,0,((1,(2,0),(0,0)),),(1,0))
    encounter = CombatArena(arena, engine=True)
    assert encounter.snapshot(4,0)["total"] == 1
    assert not encounter.claim(1,0)
    assert encounter.arm("photon")
    assert encounter.strike(4,0,1.,"left") == "miss"
    assert not encounter.trail and encounter.kills == 0
    assert encounter.strike(1,0,2.,"right") == "hit"
    assert encounter.strike(1,0,3.,"right") == "kill"
    assert encounter.claim(0,0)
