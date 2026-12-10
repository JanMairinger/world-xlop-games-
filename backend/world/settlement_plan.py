"""Versioned, deterministic v3 settlement plans; no changes to base terrain."""
from collections import deque
from hashlib import sha256

from .infinite import CHUNK_SIZE, LEGACY_HEIGHT, LEGACY_WIDTH, REGION_SIZE

PLAN_VERSION = 1
BUILDING_KINDS = frozenset({"house", "well", "market", "ruins"})
OBJECT_KINDS = frozenset({"snow_bloom", "river_stone", "sun_seed"})
SETTLEMENT_KINDS = ("hamlet", "village", "town")
OFFSETS = ((0, -1), (-1, 0), (1, 0), (0, 1))
RADIUS = 7
MAX_PATHS = 48
# The repertoire differs by climate without changing the terrain collision map.
PICKUP = {
    "snow": "snow_bloom", "wetland": "river_stone", "mountain": "river_stone",
    "desert": "sun_seed", "forest": "sun_seed", "meadow": "sun_seed", "mystic": "snow_bloom",
}
SCALES = {
    "hamlet": ("house", "well"),
    "village": ("house", "well", "house", "ruins"),
    "town": ("well", "house", "market", "house", "ruins", "house"),
}
PREFIX = ("Stříbrný", "Tichý", "Strážný", "Mlžný", "Severní", "Jantarový")
SUFFIX = {"hamlet": "dvůr", "village": "brod", "town": "trh"}


def _neighbors(point):
    x, y = point
    return ((x + dx, y + dy) for dx, dy in OFFSETS)


def _paths(center, open_tiles):
    if center not in open_tiles:
        return {}, {}
    previous = {center: None}
    distances = {center: 0}
    next_tiles = deque([center])
    while next_tiles:
        point = next_tiles.popleft()
        for neighbor in _neighbors(point):
            if neighbor in open_tiles and neighbor not in previous:
                previous[neighbor] = point
                distances[neighbor] = distances[point] + 1
                next_tiles.append(neighbor)
    return previous, distances


def _walkable(engine, region):
    cx, cy = region.center
    min_x, max_x = cx-RADIUS, cx+RADIUS
    min_y, max_y = cy-RADIUS, cy+RADIUS
    sites = set()
    # Read each intersecting chunk once, even with a tiny terrain cache.
    for y in range(min_y//CHUNK_SIZE*CHUNK_SIZE, max_y+1, CHUNK_SIZE):
        for x in range(min_x//CHUNK_SIZE*CHUNK_SIZE, max_x+1, CHUNK_SIZE):
            chunk = engine.chunk_at(x, y)
            if chunk is None or chunk.region_id != region.id:
                continue
            for row, tiles in enumerate(chunk.tiles):
                for col, tile in enumerate(tiles):
                    px, py = chunk.x+col, chunk.y+row
                    if (tile in ".=" and min_x <= px <= max_x and min_y <= py <= max_y
                            and (chunk.landmark is None or chunk.landmark[1:] != (px, py))):
                        sites.add((px, py))
                    elif (tile in ".=" and (px, py) == region.center):
                        # A canonical landscape landmark may stand at the
                        # settlement hub. Keep that real passage unoccupied.
                        sites.add((px, py))
    return sites


def plan(region, engine) -> dict | None:
    """Lay out one small settlement on committed v3 terrain, or leave it wild.

    Only central cells are sampled. The plan is keyed by the immutable region
    ID and committed DNA, independent of discovery order, cache and restart.
    Buildings are interactive overlays; their plots do not replace terrain.
    A planned building may not sever any passage inside the sampled window.
    """
    if (getattr(engine, "version", None) != 3 or
            not (getattr(region, "width", None) == getattr(region, "height", None) == REGION_SIZE) or
            engine.region_at(region.x, region.y) != region or
            (0 <= region.x < LEGACY_WIDTH and 0 <= region.y < LEGACY_HEIGHT)):
        return None
    dna = engine.dna(region)
    if dna is None:
        return None
    center = region.center
    open_tiles = _walkable(engine, region)
    initial, _ = _paths(center, open_tiles)
    if len(initial) < 14:
        return None

    token = bytes.fromhex(region.id)
    design = sha256(b"xlop-settlement-v1\0" + token).digest()
    kind = SETTLEMENT_KINDS[design[0] % len(SETTLEMENT_KINDS)]

    def rank(point):
        x, y = point
        return sha256(token + x.to_bytes(4, "big", signed=True) + y.to_bytes(4, "big", signed=True)).digest()

    # Build just off the center; do not turn an isolated access path into an
    # obstacle. Removing any planned plots keeps the original walkable component.
    open_tiles = set(initial)
    candidates = sorted((p for p in initial if 2 <= abs(p[0]-center[0]) + abs(p[1]-center[1]) <= 9),
                        key=lambda p: (abs(abs(p[0]-center[0]) + abs(p[1]-center[1]) - 5), rank(p)))
    plots = []
    for point in candidates:
        if len(plots) == len(SCALES[kind]):
            break
        if any(abs(point[0]-q[0]) + abs(point[1]-q[1]) < 2 for q in plots):
            continue
        removed = set(plots) | {point}
        available = open_tiles - removed
        connected, _ = _paths(center, available)
        if len(connected) == len(available):
            plots.append(point)
    if len(plots) < 2:
        return None
    # Sparse terrain can support a hamlet but not a town. Advertise the scale
    # we can actually lay out rather than leaving half a settlement plan.
    if len(plots) < 4:
        kind, plots = "hamlet", plots[:2]
    elif len(plots) < 6 and kind == "town":
        kind, plots = "village", plots[:4]
    name = dna.get("motif") or f"{PREFIX[design[1] % len(PREFIX)]} {SUFFIX[kind]}"
    available = open_tiles - set(plots)
    paths, distances = _paths(center, available)
    roads = {center}
    for point in plots:
        access = min((n for n in _neighbors(point) if n in paths), key=lambda n: (distances[n], rank(n)))
        while access not in roads:
            roads.add(access)
            access = paths[access]
    if len(roads) > MAX_PATHS:
        return None
    # Pickups lie off roads and plots next to a real road, unlike structural
    # overlays and path markers. All lists have a stable ordering for storage.
    pickups = sorted(set(n for p in roads for n in _neighbors(p)) & (available-roads), key=rank)
    if not pickups:
        return None
    return {
        "version": PLAN_VERSION, "name": name, "kind": kind,
        "buildings": [{"kind": typ, "x": p[0], "y": p[1]} for typ, p in zip(SCALES[kind], plots)],
        "paths": [{"x": x, "y": y} for x, y in sorted(roads, key=lambda p: (p[1], p[0]))],
        "objects": [{"kind": PICKUP[dna["biome"]], "x": x, "y": y} for x, y in
                    pickups[:SETTLEMENT_KINDS.index(kind)+1]],
    }
