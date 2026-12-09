"""The settlement overlay may never redesign inherited geography."""
from dataclasses import replace

import pytest

from world.evolution import Evolution
from world.infinite import Infinite, PORTAL_TARGETS
from world.settlement_plan import (MAX_PATHS, RADIUS, OBJECT_KINDS, BUILDING_KINDS,
                                   SETTLEMENT_KINDS, SCALES, plan)


class CountingWorld(Infinite):
    reads = 0

    def chunk_at(self, x, y):
        self.reads += 1
        return super().chunk_at(x, y)


def point(row):
    return row["x"], row["y"]


def adjacent(p):
    x, y = p
    return {(x-1, y), (x+1, y), (x, y-1), (x, y+1)}


@pytest.mark.parametrize("endpoint", PORTAL_TARGETS)
def test_placements_are_bounded_on_real_passable_tiles_and_not_overlaid(endpoint):
    world = CountingWorld("lumiflora", cache_size=1)
    region = world.region_at(*endpoint)
    world.commit(region, world.fallback(region))
    result = plan(region, world)
    assert world.reads == 9
    assert result["version"] == 1
    assert [b["kind"] for b in result["buildings"]] == list(SCALES[result["kind"]])
    assert {b["kind"] for b in result["buildings"]} <= BUILDING_KINDS
    assert {o["kind"] for o in result["objects"]} <= OBJECT_KINDS
    assert 0 < len(result["objects"]) <= 3
    assert 1 <= len(result["paths"]) <= MAX_PATHS
    buildings, paths, pickups = ({point(row) for row in result[key]}
                                  for key in ("buildings", "paths", "objects"))
    assert not (buildings & paths or paths & pickups or buildings & pickups)
    assert all(adjacent(p) & paths for p in buildings | pickups)
    assert region.center in paths
    for x, y in buildings | paths | pickups:
        assert world.passable(x, y)
        assert world.region_at(x, y) == region
        assert abs(x-region.center[0]) <= RADIUS and abs(y-region.center[1]) <= RADIUS
    available = paths - {region.center}
    visited, queue = {region.center}, [region.center]
    while queue:
        for p in adjacent(queue.pop()) & available:
            visited.add(p)
            available.remove(p)
            queue.append(p)
    assert visited == paths
    assert not ((buildings | pickups) & set(PORTAL_TARGETS))


def test_determinism_order_cache_and_dna_motif():
    first = Infinite("lumiflora", radius=1, cache_size=1)
    second = Infinite("lumiflora", radius=4, cache_size=14)
    points = [(-1, 11), (14, -1), (76, 64), (128, 60)]
    for world, sequence in ((first, points), (second, reversed(points))):
        for coords in sequence:
            region = world.region_at(*coords)
            dna = world.fallback(region)
            if coords == (-1, 11):
                dna = dna | {"biome": "snow", "motif": "Zimní světlo"}
            world.commit(region, dna)
    for coords in points:
        r = first.region_at(*coords)
        d = first.dna(r)
        before = first.chunk_at(*r.center).public()
        output = plan(r, first)
        assert output == plan(second.region_at(*coords), second)
        assert first.chunk_at(*r.center).public() == before and first.dna(r) == d
        if coords == (-1, 11):
            assert output["name"] == "Zimní světlo"
            assert {o["kind"] for o in output["objects"]} == {"snow_bloom"}
    assert {plan(first.region_at(*p), first)["kind"] for p in points} == set(SETTLEMENT_KINDS)


def test_refuses_uncommitted_incorrect_and_legacy_regions():
    world = Infinite("lumiflora")
    region = world.region_at(-1, 11)
    assert plan(None, world) is None
    assert plan(region, world) is None
    assert world.cached_count == 0
    world.commit(region, world.fallback(region))
    assert plan(replace(region, x=0), world) is None
    older = Evolution("lumiflora")
    area = older.region_at(64, 11)
    older.commit(area, older.fallback(area))
    assert plan(area, older) is None
    assert older.cached_count == 0
