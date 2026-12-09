"""Contract tests for the pinned procedural base, independent of persistence."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json

import pytest

from world.genesis import GATE_Y, HEIGHT, VILLAGE_WIDTH, WIDTH, Genesis
from world.map_data import DEFAULT_WORLD_PATH, load_world


def serialized(chunk):
    return json.dumps(chunk.public(), sort_keys=True, separators=(",", ":")).encode()


def test_v1_reference_geometry_and_stable_bytes():
    generator = Genesis("gemma-village")
    assert [r.width for r in generator.regions] == [13, 8, 8, 5]
    assert [r.x for r in generator.regions] == [30, 43, 51, 59]
    assert all(r.path.count("/") == 2 for r in generator.regions)
    assert generator.cached_count == 0
    digest = [sha256(serialized(generator.chunk_at(*r.center))).hexdigest()
              for r in generator.regions]
    assert digest == [
        "51f7c51bbb29fd7cb40c30337b98961566940dbaf9e7969f2d578dcd6ed1a13d",
        "08ad0ddd16df24f04961fba3fa29da9de0f2be02a710f1b392b898ea742cbb56",
        "7ab35f81c06bd4caa3abe93c58f19ad25d6a4c0a9d282a95331b677a46ce0f6a",
        "b2033b7b89aa3a158676e99d6a37417cb7ea6a31ac4f22666e5c1f0a633831d5",
    ]


def test_lazy_lru_eviction_restart_and_mutation_safety():
    generator = Genesis("persisted", cache_size=2)
    a, b, c, _ = generator.regions
    first = generator.chunk_at(*a.center)
    second = generator.chunk_at(*b.center)
    assert generator.chunk_at(*a.center) is first  # mark A recent
    generator.chunk_at(*c.center)
    assert generator.cached_count == 2
    assert generator.chunk_at(*a.center) is first
    regenerated = generator.chunk_at(*b.center)
    assert regenerated is not second
    assert serialized(regenerated) == serialized(second)
    export = first.public()
    export["tiles"][0] = "changed"
    export["center"]["x"] = -1
    assert serialized(first) == serialized(Genesis("persisted").chunk_at(*a.center))


def test_concurrent_requests_and_reverse_exploration_match():
    generator = Genesis("Aethel_153")
    reverse = Genesis("Aethel_153", cache_size=1)
    points = [r.center for r in generator.regions]
    expected = [serialized(reverse.chunk_at(*p)) for p in reversed(points)][::-1]
    with ThreadPoolExecutor(max_workers=8) as pool:
        actual = list(pool.map(lambda p: serialized(generator.chunk_at(*p)), points * 12))
    assert actual == expected * 12
    assert generator.cached_count == 3
    different = Genesis("Aethel_154")
    for p in points:
        assert generator.chunk_at(*p).id != different.chunk_at(*p).id
        assert generator.chunk_at(*p).tiles != different.chunk_at(*p).tiles


def test_village_gateway_shared_edges_and_all_generated_terrain_reachable():
    generator = Genesis("Lyria", cache_size=4)
    legacy = load_world(DEFAULT_WORLD_PATH)
    gate = VILLAGE_WIDTH - 1, GATE_Y
    assert not legacy.passable(*gate)  # authored map is unchanged
    assert legacy.passable(gate[0] - 1, gate[1])
    assert WIDTH == 64 and HEIGHT == legacy.height and VILLAGE_WIDTH == legacy.width
    for x in range(VILLAGE_WIDTH, WIDTH):
        assert not generator.passable(x, 0)
        assert not generator.passable(x, HEIGHT - 1)
        assert sum(r.x <= x < r.x + r.width for r in generator.regions) == 1
    for y in range(HEIGHT):
        assert not generator.passable(WIDTH - 1, y)
    for left, right in zip(generator.regions, generator.regions[1:]):
        assert left.x + left.width == right.x
        assert [y for y in range(HEIGHT)
                if generator.passable(right.x - 1, y) and generator.passable(right.x, y)] == [GATE_Y]

    def passable(x, y):
        return ((x, y) == gate or legacy.passable(x, y)
                or generator.passable(x, y))

    seen = {legacy.spawn}
    pending = [legacy.spawn]
    while pending:
        x, y = pending.pop()
        for p in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if p not in seen and passable(*p):
                seen.add(p)
                pending.append(p)
    assert gate in seen
    assert all(r.center in seen for r in generator.regions)
    assert all((x, y) in seen for x in range(VILLAGE_WIDTH, WIDTH) for y in range(HEIGHT)
               if generator.passable(x, y))


@pytest.mark.parametrize("seed", [None, "", "-", "/", "a/b", "a\0b", "é", "a" * 65, "a\n"])
def test_invalid_seeds_fail_closed(seed):
    with pytest.raises(ValueError, match="seed"):
        Genesis(seed)


@pytest.mark.parametrize("kwargs", [
    {"version": 2}, {"version": True}, {"cache_size": 0}, {"cache_size": 17},
    {"cache_size": True}, {"cache_size": 1.5},
])
def test_unbounded_cache_or_unpinned_version_is_rejected(kwargs):
    with pytest.raises(ValueError):
        Genesis("seed1", **kwargs)


def test_outside_or_invalid_coordinates_never_generate():
    generator = Genesis("seed1")
    for x, y in ((-1, 0), (0, 0), (WIDTH, 0), (30, HEIGHT), (30, -1), (31.0, 11),
                 (30, True), (30, "11"), (None, 11)):
        assert generator.chunk_at(x, y) is None
        assert not generator.passable(x, y)
    assert generator.cached_count == 0
