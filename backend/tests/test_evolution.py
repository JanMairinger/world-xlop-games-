"""Evolution kernel tests: geometry, novelty, migration boundary and cache safety."""
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json

import pytest

from world.evolution import (
    BIOMES, CHUNK_SIZE, GATEWAY, HEIGHT, ORIGIN_X, SIMILARITY_THRESHOLD,
    WIDTH, Evolution, validate_dna,
)


def built(seed="lyria-demo", cache_size=8):
    engine = Evolution(seed, cache_size=cache_size)
    for region in engine.regions:
        engine.commit(region, engine.prepare(region, None))
    return engine


def world_tiles(engine):
    n = CHUNK_SIZE
    chunks = [engine.chunk_at(x, y)
              for y in range(0, HEIGHT, n) for x in range(ORIGIN_X, WIDTH, n)]
    return {(chunk.x + dx, chunk.y + dy): tile
            for chunk in chunks for dy, row in enumerate(chunk.tiles)
            for dx, tile in enumerate(row)}


@pytest.mark.parametrize("seed", ("lyria-demo", "Krome", "Aethel_42", "boundaries1"))
def test_recursive_rectangles_cover_new_coordinates_but_not_legacy(seed):
    engine = Evolution(seed)
    assert len(engine.regions) == 7
    assert len({r.id for r in engine.regions}) == 7
    assert len({r.path for r in engine.regions}) == 7
    assert {r.width for r in engine.regions} >= {16, 24}
    assert {r.height for r in engine.regions} >= {16, 24}
    reached = Counter((x, y) for r in engine.regions
                      for x in range(r.x, r.x + r.width)
                      for y in range(r.y, r.y + r.height))
    assert set(reached.values()) == {1}
    assert set(reached) == {(x, y) for y in range(HEIGHT) for x in range(ORIGIN_X, WIDTH)}
    assert all(engine.region_at(*point) is not None for point in reached)
    for point in ((62, 11), (63, 11), (29, 11), (ORIGIN_X, -1), (WIDTH, 0), (ORIGIN_X, HEIGHT)):
        assert engine.region_at(*point) is None
        assert engine.chunk_at(*point) is None
        assert not engine.passable(*point)
    assert all(r.path.count("/") <= 3 for r in engine.regions)
    assert engine.cached_count == 0


@pytest.mark.parametrize("seed", ("lyria-demo", "Krome", "Aethel_42", "boundaries1"))
def test_all_walkable_tiles_and_landmarks_reachable_via_naturally_open_seams(seed):
    engine = built(seed)
    grid = world_tiles(engine)
    walkable = {p for p, tile in grid.items() if tile in ".="}
    assert GATEWAY in walkable
    queue = deque([GATEWAY])
    visited = {GATEWAY}
    while queue:
        x, y = queue.popleft()
        for other in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if other in walkable and other not in visited:
                visited.add(other)
                queue.append(other)
    assert visited == walkable
    for region in engine.regions:
        assert region.center in visited
        kind, x, y = engine.landmark(region, engine.dna(region))
        assert (x, y) in visited and engine.region_at(x, y) == region
        chunk = engine.chunk_at(x, y)
        assert chunk.public()["landmark"] == {"kind": kind, "x": x, "y": y}
        assert chunk.public()["regionId"] == region.id
    # Every physical seam has a shared traversable edge, even where biome changes.
    for x in range(ORIGIN_X + CHUNK_SIZE, WIDTH, CHUNK_SIZE):
        for y in range(0, HEIGHT, CHUNK_SIZE):
            assert any((x - 1, yy) in walkable and (x, yy) in walkable
                       for yy in range(y, y + CHUNK_SIZE))
    for y in range(CHUNK_SIZE, HEIGHT, CHUNK_SIZE):
        for x in range(ORIGIN_X, WIDTH, CHUNK_SIZE):
            assert any((xx, y - 1) in walkable and (xx, y) in walkable
                       for xx in range(x, x + CHUNK_SIZE))


def test_uncommitted_is_lazy_and_committed_dna_is_immutable():
    e = Evolution("laziness")
    r = e.region_at(*GATEWAY)
    assert e.chunk_at(*GATEWAY) is None
    assert e.dna(r) is None
    candidate = e.prepare(r, None)
    assert e.cached_count == 0
    e.commit(r, candidate)
    candidate["motif"] = "Lyria"
    assert "motif" not in e.dna(r)
    e.commit(r, e.dna(r))
    with pytest.raises(ValueError, match="immutable"):
        e.commit(r, candidate)
    assert e.cached_count == 0
    chunk = e.chunk_at(*GATEWAY)
    assert e.cached_count == 1
    caller = chunk.public()
    caller["tiles"][0] = "anything"
    assert "anything" not in chunk.tiles


def test_restarts_reverse_requests_threads_eviction_and_different_seeds():
    e, second, unrelated = (built("lyria-demo", 2), built("lyria-demo", 3), built("Krome", 2))
    n = CHUNK_SIZE
    points = [(x, y) for x in range(ORIGIN_X, WIDTH, n) for y in range(0, HEIGHT, n)]
    def snapshot(engine, point):
        return json.dumps(engine.chunk_at(*point).public(), sort_keys=True, separators=(",", ":"))
    first = {p: snapshot(e, p) for p in points}
    with ThreadPoolExecutor(max_workers=8) as pool:
        second_run = dict(zip(points[::-1], pool.map(lambda p: snapshot(second, p), points[::-1])))
    assert first == second_run
    assert e.cached_count == 2 and second.cached_count == 3
    assert snapshot(e, points[0]) == first[points[0]]  # evicted then regenerated
    assert any(first[p] != snapshot(unrelated, p) for p in points)
    assert sha256(first[(64, 8)].encode()).hexdigest() == "e46241af33012a48faa053925ae6e5c2e1c2ab4f0f336101908b973f68cad565"


def test_seeded_terrain_profiles_are_visibly_distinct_and_not_only_unique_ids():
    e = built()
    grid = world_tiles(e)
    distributions = {}
    for r in e.regions:
        distributions[e.dna(r)["biome"]] = Counter(grid[x, y]
            for x in range(r.x, r.x + r.width) for y in range(r.y, r.y + r.height))
    assert set(distributions) == set(BIOMES)
    ratios = {biome: {k: v / sum(counts.values()) for k, v in counts.items()}
              for biome, counts in distributions.items()}
    assert ratios["forest"]["T"] >= .35
    assert ratios["wetland"]["~"] >= .30
    assert ratios["mountain"]["#"] >= .20
    assert ratios["desert"]["."] >= .65
    assert ratios["meadow"]["."] >= .60
    assert ("~" in ratios["mystic"] and "#" in ratios["snow"])


def test_originality_detects_exact_duplicates_and_bounds_repeated_model_style():
    e = Evolution("lyria-demo")
    source = e.regions[0]
    replica = e.prepare(source, None)
    assert e.similarity(source, replica, source, replica | {"motif": "Kromé"}) == 1
    assert all(e.similarity(source, replica, other, e.fallback(other)) < SIMILARITY_THRESHOLD
               for other in e.regions[1:])
    shared = replica | {"motif": "Kamenná vzpomínka, Aethel"}
    results = [e.prepare(r, shared) for r in e.regions]
    assert len({d["biome"] for d in results}) >= 4
    assert all(d.get("motif") == shared["motif"] for d in results)
    other = Evolution("lyria-demo")
    reverse = {}
    for r in reversed(other.regions):
        reverse[r.id] = other.prepare(r, shared)
        other.commit(r, reverse[r.id])
    assert [reverse[r.id] for r in e.regions] == results
    assert e.cached_count == 0 and other.cached_count == 0


@pytest.mark.parametrize("field,value", [
    ("version", True), ("version", 1), ("biome", "city"), ("biome", []),
    ("landmark", "palace"), ("landmark", {}),
    ("elevation", "45"), ("roughness", 99.0), ("humidity", -1),
    ("temperature", 101), ("water", False),
    ("motif", "https://example.test"), ("motif", "evil.test"),
    ("motif", "<img>"), ("motif", "a\nb"), ("motif", " " * 49),
    ("motif", "—"), ("command", "anything"),
])
def test_untrusted_dna_rejects_bad_enums_types_arbitrary_actions_and_urls(field, value):
    engine = Evolution("validation")
    region = engine.regions[-1]
    proposal = engine.fallback(region) | {field: value}
    with pytest.raises(ValueError):
        validate_dna(proposal)
    with pytest.raises(ValueError):
        engine.prepare(region, proposal)
    assert engine.cached_count == 0 and engine.dna(region) is None


@pytest.mark.parametrize("seed,cache", [("", 2), ("a/b", 2), ("a" * 65, 2), ("a", 0), ("a", 30), ("a", True)])
def test_limits(seed, cache):
    with pytest.raises(ValueError):
        Evolution(seed, cache)


def test_server_requires_v3_autonomous_lore_and_drops_bad_optional_geography():
    from world.companions import _validate_v2_proposal

    context = {"category": "legend", "evolution": True}
    ordinary = {"type": "lore", "category": "legend", "title": "Píseň písku", "text": "Zavál vítr."}
    draft = ordinary | {"evolution": {"kind": "settlement", "text": "Větrná stráž"}}

    def check(action, authority, ctx=context):
        return _validate_v2_proposal({"action": action}, "request", "lore", ctx, allow_evolution=authority)

    assert check(ordinary, True) == ordinary
    assert check(ordinary, False) == ordinary
    assert check(draft, True) == draft
    with pytest.raises(ValueError):
        check(draft, False)
    with pytest.raises(ValueError):
        check(draft, True, {"category": "legend"})
    for malformed in ({"kind": "admin", "text": "zakázané"},
                      {"kind": "name", "text": "https://example.test"},
                      {"kind": "motif", "code": "anything"}):
        assert check(ordinary | {"evolution": malformed}, True) == ordinary
