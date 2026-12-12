"""Castle combat has no database, clock, networking or model dependency."""
from itertools import permutations

import pytest

from test_dream_blueprint import BLUEPRINT
from world.combat_engine import FULL_MASK, PLAYER_HP, SWORD_COOLDOWN, TOTAL
from world.dream_combat import CombatEncounter, inside_castle
from world.dream_land import EXIT, SLOTS, STEPS, TERRACE, WALK, compile_land, reachable


@pytest.fixture
def castle():
    return compile_land(BLUEPRINT,-64,-32,"a"*64)


def test_all_screen_orders_and_kits_have_ten_safe_distinct_spawns_and_tower_chest():
    for style in TERRACE:
        for i, order in enumerate(permutations(SLOTS)):
            land = compile_land({**BLUEPRINT,"order":list(order),
                                 "castle":{"version":1,"style":style}},-64,32,str(i)*64)
            encounter = CombatEncounter(land)
            safe = (land.door[0],land.door[1]-1)
            assert inside_castle(land,*safe) and not inside_castle(land,*land.door)
            assert not inside_castle(land,*land.exit)
            walk = reachable(land.tiles,EXIT)
            positions = [e.pos for e in encounter.enemies]
            assert len(set(positions)) == TOTAL
            assert positions == [e.pos for e in CombatEncounter(land).enemies]
            assert [sum(e.zone==z for e in encounter.enemies)
                    for z in [(30,37),(23,28),(11,21)]] == [4,3,3]
            assert all(p != safe and inside_castle(land,*p) and
                       (p[0]-land.x,p[1]-land.y) in walk for p in positions)
            assert encounter.chest == land.point((44,12))
            assert encounter.chest not in {land.point(land.finale), *positions}
            assert inside_castle(land,*encounter.chest)


def test_sword_uses_range_cardinal_wall_checks_cooldown_and_optional_facing(castle):
    combat = CombatEncounter(castle)
    x,y = castle.point((31,35))
    enemy = combat.enemies[0]
    enemy.pos = (x,y-2)
    assert combat.strike(x,y,0.,"down") == "miss"
    assert combat.strike(x,y,.1,"up") == "cooldown"
    assert combat.strike(x,y,1.,"up") == "hit" and enemy.hp == 1
    assert combat.strike(x,y,2.) == "kill" and combat.defeated == 1
    assert combat.strike(*castle.exit,3.) == "unavailable"
    assert combat.strike(x,y,3.,"sideways") == "unavailable"
    # Same column and within reach, but one of the true screen wall tiles
    # sits between them. Neither a sword swing nor pursuit crosses it.
    def wall_column():
        for i in range(18,45):
            if castle.tiles[29][i] not in WALK:
                return i
        raise AssertionError("screen wall required")
    column = wall_column()
    for e in combat.enemies:
        e.pos = castle.point((40,16))
    combat.enemies[0].pos = castle.point((column,28))
    assert combat.strike(*castle.point((column,30)),3.,"up") == "miss"
    combat.enemies[0].pos = castle.point((32,34))
    assert combat.strike(x,y,4.) == "miss" # diagonal, even with auto aim
    combat.enemies[0].pos = castle.point((31,32))
    assert combat.strike(x,y,5.) == "miss" # unobstructed, but range 3


def test_progress_is_exact_private_and_treasure_requires_all_ten(castle):
    mask = (1 << 2) | (1 << 6)
    first, other = CombatEncounter(castle, defeated=mask), CombatEncounter(castle)
    assert first.kills == 2 and other.kills == 0
    assert {e["id"] for e in first.snapshot(*first.chest)["enemies"]} == {1,2,4,5,6,8,9,10}
    assert not first.claim(*first.chest)
    now = 0.
    while first.enemies:
        enemy = first.enemies[-1]
        x,y = enemy.pos
        assert first.strike(x,y,now) == "hit"
        assert first.strike(x,y,now+SWORD_COOLDOWN+.01) == "kill"
        now += 1.
    assert first.kills == TOTAL and first.defeated == FULL_MASK
    assert first.snapshot(*first.chest)["phase"] == "treasure"
    assert not first.claim(*castle.exit)
    assert not first.claim(first.chest[0]-1,first.chest[1]+1)
    assert first.claim(first.chest[0]-1,first.chest[1])
    assert not first.claim(*first.chest)
    assert first.snapshot(*first.chest)["phase"] == "claimed"
    assert CombatEncounter(castle,claimed=True,defeated=0).kills == TOTAL
    assert other.kills == 0 and not other.claimed and len(other.enemies) == TOTAL


def test_bounded_simulation_and_defeat_reset_keep_confirmed_kills(castle):
    combat = CombatEncounter(castle,defeated=1 << 9)
    enemy = combat.enemies[0]
    x,y = enemy.pos
    player = next((x+dx,y+dy) for dx,dy in STEPS if inside_castle(castle,x+dx,y+dy))
    assert combat.tick(*castle.exit,0.) is False
    combat.tick(*player,0.)
    assert combat.hp == PLAYER_HP
    assert combat.tick(*player,.1) is False and combat.hp == PLAYER_HP
    for i in range(1,80):
        combat.tick(*player,.43*i)
        assert len({e.pos for e in combat.enemies}) == len(combat.enemies)
        assert all(inside_castle(castle,*e.pos) for e in combat.enemies)
        if combat.knockouts:
            break
    assert combat.knockouts == 1
    assert combat.hp == PLAYER_HP and combat.event == "ko"
    assert combat.defeated == 1 << 9 and combat.kills == 1
    assert [e.id for e in combat.enemies] == list(range(1,10))
    assert all(e.hp == 2 and e.pos == e.home for e in combat.enemies)


def test_active_zombies_can_be_fought_and_chest_reached_from_inner_gate(castle):
    from collections import deque

    def path(source, target):
        frontier, prior = deque([source]), {source:None}
        while frontier:
            point = frontier.popleft()
            if point == target:
                route = []
                while prior[point] is not None:
                    route.append(point)
                    point = prior[point]
                return route[::-1]
            for dx,dy in STEPS:
                p = (point[0]+dx,point[1]+dy)
                if p not in prior and inside_castle(castle,*p):
                    prior[p] = point
                    frontier.append(p)
        raise AssertionError("all courtyard and tower points must be connected")

    encounter = CombatEncounter(castle)
    player = (castle.door[0],castle.door[1]-1)
    for step in range(400):
        now = step*.27
        encounter.tick(*player,now)
        if not encounter.enemies:
            break
        result = encounter.strike(*player,now)
        if result == "miss":
            target = min(encounter.enemies,key=lambda e:len(path(player,e.pos)))
            route = path(player,target.pos)
            if route:
                player = route[0]
    assert encounter.kills == TOTAL
    for player in path(player,encounter.chest):
        assert inside_castle(castle,*player)
        if encounter.claim(*player):
            break
    assert encounter.claimed


def test_engine_weapons_reload_projectiles_and_wall_authority(castle):
    from world.combat_engine import MAGAZINE, RESERVE

    e = CombatEncounter(castle, engine=True)
    x,y = castle.point((31,35))
    mob = e.enemies[0]
    mob.pos = (x,y-3)
    for other in e.enemies[1:]:
        other.pos = castle.point((42,16))
    assert e.strike(x,y,0.,"up") == "miss"  # outside sword range
    assert e.arm("auto")
    assert e.strike(x,y,1.) == "unavailable"
    assert e.strike(x,y,1.,"up") == "hit" and mob.pose == "hit"
    assert e.ammo == MAGAZINE-1
    assert e.arm("photon")
    assert e.strike(x,y,1.1,"up") == "cooldown"  # weapon swap cannot bypass cadence
    assert e.strike(x,y,2.,"up") == "kill"
    assert e.snapshot(x,y)["trail"] == [{"x":x,"y":y-i} for i in range(1,4)]
    assert not e.guard(3.) and not e.reload(3.)
    column = next(c for c in range(18,45) if castle.tiles[29][c] not in WALK
                  and castle.tiles[30][c] in WALK and castle.tiles[28][c] in WALK)
    e.enemies[0].pos = castle.point((column,28))
    assert e.strike(*castle.point((column,30)),3.,"up") == "miss"
    assert e.trail == []  # the very first blocked tile terminates the trace
    assert e.arm("auto") and e.ammo == MAGAZINE-1
    e.ammo = 1
    assert e.strike(x,y,4.,"up") == "miss"
    assert e.strike(x,y,4.5,"up") == "empty"
    assert e.reload(5.) and not e.reload(5.1)
    assert e.strike(x,y,5.5,"up") == "cooldown"
    e.tick(x,y,6.)
    assert (e.ammo,e.reserve) == (MAGAZINE,RESERVE-MAGAZINE)
    assert e.snapshot(x,y)["loadout"] == dict(weapon="auto",ammo=MAGAZINE,reserve=RESERVE-MAGAZINE,
                                               reloading=False,guarding=False)


def test_engine_guard_parry_and_named_poses(castle):
    encounter = CombatEncounter(castle, defeated=FULL_MASK ^ (1 << 2), engine=True)
    mob = encounter.enemies[0]
    x,y = mob.pos
    player = next((x+dx,y+dy) for dx,dy in STEPS if inside_castle(castle,x+dx,y+dy))
    encounter.tick(*player,1.)
    assert mob.pose in ("windup","guard")
    mob.pose, mob.guard_until = "guard",1.55
    assert encounter.strike(*player,1.2) == "blocked" and mob.hp == 2
    assert encounter.guard(1.7)
    assert not encounter.guard(1.75)
    assert encounter.strike(*player,2.2) == "cooldown"
    assert encounter.tick(*player,2.2)
    assert encounter.hp == PLAYER_HP and encounter.event == "parry" and mob.pose == "attack"
    assert encounter.strike(*player,2.3) == "hit" and mob.pose == "hit"
    assert encounter.strike(*player,2.7) == "kill"
    assert encounter.kills == TOTAL
    assert encounter.claim(*encounter.chest)
    restored = CombatEncounter(castle,defeated=encounter.defeated,claimed=True,engine=True)
    assert not restored.enemies and not restored.claim(*restored.chest)
    # A legacy socket still receives its original wire format.
    raw = CombatEncounter(castle).snapshot(*encounter.chest)
    assert "loadout" not in raw and not any("pose" in q for q in raw["enemies"])
