from dataclasses import replace

from world.map_data import DEFAULT_WORLD_PATH, WorldMap, load_world
from world.planner import MAX_CHOICES, MAX_STEPS, REST, choices, public_choice, route, sites_for


def grid(rows, spawn=(1, 1), **extra):
    return WorldMap(
        {"id": "test", "sign": {"x": 1, "y": 2}, "mayor": {"x": 4, "y": 1}, **extra},
        tuple(rows), len(rows[0]), len(rows), spawn,
    )


def test_stable_shortest_path_avoids_occupied_tiles_and_navigates_around_terrain():
    world = grid((
        "#######",
        "#.....#",
        "#.T...#",
        "#.....#",
        "#######",
    ))
    start, target = (1, 1), (4, 1)
    occupied = {start, (2, 1)}
    path = route(world, start, target, occupied)
    assert path == ((1, 2), (1, 3), (2, 3), (3, 3), (4, 3), (4, 2), target)
    assert len(set(path)) == len(path)
    for (x, y), (nx, ny) in zip((start,) + path, path):
        assert abs(nx - x) + abs(ny - y) == 1
        assert world.passable(nx, ny) and (nx, ny) not in occupied
    assert route(world, start, target) == ((2, 1), (3, 1), target)


def test_refuses_occupied_destination_disconnected_region_and_invalid_coordinates():
    world = grid((
        "#########",
        "#...~...#",
        "#...T...#",
        "#########",
    ))
    assert route(world, (1, 1), (2, 1), {(2, 1)}) is None
    assert route(world, (1, 1), (5, 1)) is None
    assert route(world, (1, 1), (4, 1)) is None
    assert route(world, (0, 0), (1, 1)) is None
    assert route(world, (-1, 1), (-1, 1)) is None
    assert route(world, (1, 1), (1000, 1)) is None
    assert route(world, (1, 1), (1, 1), {(1, 1)}) == ()


def test_paths_obey_maximum_length():
    width = MAX_STEPS + 5
    world = grid(("#" * width, "#" + "." * (width - 2) + "#", "#" * width))
    assert len(route(world, (1, 1), (1 + MAX_STEPS, 1))) == MAX_STEPS
    assert route(world, (1, 1), (2 + MAX_STEPS, 1)) is None


def test_choices_project_valid_sites_only_and_avoid_recent_destinations():
    world = grid((
        "#########",
        "#...~...#",
        "#...T...#",
        "#...T...#",
        "#########",
    ), sites=[
        {"id": "here", "label": "Tady", "x": 1, "y": 1},
        {"id": "fresh", "label": "Čerstvá pěšina", "x": 2, "y": 2},
        {"id": "duplicate", "label": "Stejná dlaždice", "x": 2, "y": 2},
        {"id": "barred", "label": "Nedosažitelná pěšina", "x": 5, "y": 1},
        {"id": "first", "label": "První mýtina", "x": 3, "y": 2},
        {"id": "second", "label": "Druhá mýtina", "x": 3, "y": 3},
        {"id": "second", "label": "Duplicitní klíč", "x": 3, "y": 1},
        {"id": "rest", "label": "Nepravý odpočinek", "x": 2, "y": 1},
        {"id": "wall", "label": "Zeď", "x": 4, "y": 1},
        {"id": "boolean", "label": "Chybná dlaždice", "x": True, "y": 2},
        {"id": "bad-label", "label": "https://example.invalid", "x": 2, "y": 3},
    ])
    assert [site.id for site in sites_for(world)] == ["here", "fresh", "barred", "first", "second"]
    recent = ("first", "second")
    result = choices(world, (1, 1), recent=recent)
    assert [public_choice(site) for site in result] == [
        {"id": "rest", "label": "Odpočinek"},
        {"id": "fresh", "label": "Čerstvá pěšina"},
    ]
    assert [site.id for site in choices(world, (1, 1), {(2, 2)}, recent)] == ["rest", "second"]
    assert choices(world, (1, 1), {(2, 2), (3, 2), (3, 3)}, recent) == (REST,)


def test_default_map_has_multiple_named_reachable_destinations():
    world = load_world(DEFAULT_WORLD_PATH)
    result = choices(world, world.spawn)
    assert {site.id for site in result} == {
        "rest", "sign", "north_path", "south_path", "pond", "east_clearing",
    }
    assert all(route(world, world.spawn, site.tile) for site in result if site != REST)
    assert choices(replace(world, data=dict(world.data, sites=[])), world.spawn) == (REST,)


def test_goal_offer_cap_and_custom_world_fallback():
    world = grid(("########", "#......#", "#......#", "########"))
    assert [site.id for site in choices(world, world.spawn)] == ["rest", "sign", "square", "east_path"]
    records = [
        {"id": f"site-{x}-{y}", "label": f"Pořadí {x} {y}", "x": x, "y": y}
        for x in range(1, 7) for y in range(1, 3)
    ]
    custom = replace(world, data=dict(world.data, sites=records))
    result = choices(custom, custom.spawn)
    assert result[0] == REST and len(result) == MAX_CHOICES
    assert all(site.tile != custom.spawn for site in result[1:])
