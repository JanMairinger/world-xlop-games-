"""Signed region subdivision, immutable DNA and seam reachability."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import hashlib
import json

import pytest

from world.evolution import Evolution, validate_dna
from world.genesis import Genesis
from world.infinite import CHUNK_SIZE, PORTAL_TARGETS, REGION_SIZE, Infinite


WALKABLE = frozenset(".=")
STEPS = ((1, 0), (0, 1), (-1, 0), (0, -1))


def present(world, *point):
    region = world.region_at(*point)
    assert region is not None
    world.commit(region, world.prepare(region, None))
    return region


def all_cells(world):
    b = world.bounds
    return ((x, y) for y in range(b["minY"], b["minY"] + b["height"], REGION_SIZE)
            for x in range(b["minX"], b["minX"] + b["width"], REGION_SIZE)
            if not (0 <= x < 128 and 0 <= y < 64))


def call_digest(world, points):
    chunks = [world.chunk_at(*p).public() for p in points]
    return hashlib.sha256(json.dumps(chunks, sort_keys=True).encode()).hexdigest()


def test_signed_layout_no_initial_materialization_and_immutable_ids():
    small = Infinite("Lyria", radius=1)
    large = Infinite("Lyria", radius=4)
    shifted = Infinite("Aethel", radius=1)
    assert small.bounds == {"minX": -32, "minY": -32, "width": 192, "height": 128}
    assert large.bounds == {"minX": -128, "minY": -128, "width": 384, "height": 320}
    assert large.regions == () and large.cached_count == large.committed_count == 0
    normals = list(all_cells(small))
    assert len(normals) == 16
    for x, y in normals:
        a, b = small.region_at(x, y), large.region_at(x + 31, y + 31)
        assert a == b and a.path.startswith("outer/")
        assert a == small.resolve(a.path)
        assert a != shifted.region_at(x, y)
        assert a.width == a.height == 32
        assert small.chunk_at(x, y) is None
    for x, y in ((-33, 0), (160, 0), (0, 96), (0, -33), (0, 0), (127, 63), (0, 63), (30, 20)):
        assert small.region_at(x, y) is None
    assert large.region_at(0, 0) is None
    assert large.resolve("outer/s-0_0/r0_0") is None
    assert large.resolve("outer/s" + "9" * 99 + "_0/r0_0") is None
    assert len({small.region_at(*p).id for p in normals}) == len(normals)
    assert small.regions == ()


@pytest.mark.parametrize("seed", ["Lyria", "Lumiflora", "Aethel"])
def test_all_walkable_tiles_seams_and_portals_are_reachable(seed):
    world = Infinite(seed, radius=1, cache_size=3)
    cells = tuple(all_cells(world))
    regions = [present(world, *pos) for pos in cells]
    assert len({world.dna(r)["biome"] for r in regions}) >= 4
    chunks = {key: world.chunk_at(*key) for x, y in cells
              for key in ((u, v) for u in range(x, x + REGION_SIZE, CHUNK_SIZE)
                          for v in range(y, y + REGION_SIZE, CHUNK_SIZE))}
    walkable = {(x+u, y+v) for (x, y), c in chunks.items()
                for v, row in enumerate(c.tiles) for u, t in enumerate(row) if t in WALKABLE}
    origin = PORTAL_TARGETS[0]
    pending, seen = deque([origin]), {origin}
    while pending:
        x, y = pending.popleft()
        for dx, dy in STEPS:
            neighbor = x+dx, y+dy
            if neighbor in walkable and neighbor not in seen:
                pending.append(neighbor)
                seen.add(neighbor)
    assert seen == walkable
    assert all(p in walkable for p in PORTAL_TARGETS)
    assert all(r.center in walkable for r in regions)
    assert all(c.landmark[1:] in walkable for c in chunks.values() if c.landmark)
    assert len([c for c in chunks.values() if c.landmark]) == len(regions)
    assert world.cached_count == 3


def test_independent_order_radius_eviction_and_threaded_reads_preserve_snapshot():
    points = [(-32, 0), (-1, 11), (0, -1), (76, 64), (128, 60), (159, 95)]
    first, second = Infinite("lumiflora-echo", radius=1, cache_size=1), Infinite("lumiflora-echo", radius=4)
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda p: present(first, *p), points * 10))
        payloads = list(pool.map(lambda p: first.chunk_at(*p).public(), points * 10))
    for p in reversed(points):
        present(second, *p)
    assert payloads == [second.chunk_at(*p).public() for p in points] * 10
    assert call_digest(first, points) == call_digest(second, points)
    assert first.cached_count == 1
    assert first.committed_count == len({first.region_at(*p).id for p in points})
    assert all(p["version"] == 3 and p["regionId"] and len(p["tiles"]) == 8 for p in payloads)
    # A cached chunk emitted by the candidate must not masquerade as either older generation.
    previous = Evolution("lumiflora-echo")
    older = Genesis("lumiflora-echo")
    assert previous.region_at(127, 63).id not in {p["regionId"] for p in payloads}
    assert older.region_at(62, 11).id not in {p["regionId"] for p in payloads}


def test_dna_validation_and_first_commit_are_immutable():
    world = Infinite("Lyria")
    region = world.region_at(-1, 11)
    dna = world.prepare(region, None)
    clean = validate_dna(dna)
    assert clean["version"] == 2  # Reuse the bounded DNA vocabulary, not old topology.
    with pytest.raises(ValueError):
        world.commit(replace(region, x=region.x-32), dna)
    for hostile in (dna | {"water": True}, dna | {"biome": "invalid"}, dna | {"motif": "<img>"},
                    dna | {"x": 999}, dna | {"version": 3}):
        with pytest.raises(ValueError):
            world.prepare(region, hostile)
    world.commit(region, dna)
    revision = world.dna(region)
    revision["water"] = -1
    assert world.dna(region) == clean
    with pytest.raises(ValueError):
        world.commit(region, clean | {"water": (clean["water"] + 1) % 101})


@pytest.mark.parametrize("kwargs", [{"radius": 0}, {"radius": True}, {"radius": 5},
                                    {"cache_size": 0}, {"cache_size": 33}])
def test_config_refuses_invalid_bounds(kwargs):
    with pytest.raises(ValueError):
        Infinite("lyria", **kwargs)
