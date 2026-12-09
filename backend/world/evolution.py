"""Genesis v2: deterministic geography extending, never regenerating, Genesis v1.

Logical territories are rectangles in a binary hierarchy of integer Fibonacci
splits. The renderer/collision layer materializes independent 8x8 chunks only
after the territory's DNA has been committed; SQL is the authority for that DNA.
All paths use world coordinates. A hashed seam picks the same traversable spot
from both sides, irrespective of biome, DNA, cache, or order of discovery.
"""
from collections import Counter, OrderedDict, deque
from dataclasses import dataclass
from hashlib import sha256
import re
from threading import RLock
import unicodedata

ORIGIN_X = 64
WIDTH = 128
HEIGHT = 64
CHUNK_SIZE = 8
GATEWAY = (64, 11)
VERSION = 2
DEFAULT_CACHE_SIZE = 8
MAX_CACHE_SIZE = 24
MAX_DEPTH = 3
SIMILARITY_THRESHOLD = 0.84

DNA_FIELDS = ("elevation", "roughness", "humidity", "temperature", "water", "vegetation")
# The baseline uses all seven profiles exactly once. Numeric traits are
# elevation, roughness, humidity, temperature, water, vegetation (0..100).
_PROFILES = {
    "forest": ((42, 30, 75, 58, 18, 82), "grove"),
    "meadow": ((28, 14, 53, 65, 14, 46), "spring"),
    "mountain": ((84, 83, 39, 36, 12, 24), "peak"),
    "wetland": ((18, 19, 92, 63, 81, 65), "spring"),
    "desert": ((35, 40, 12, 91, 4, 12), "oasis"),
    "snow": ((69, 58, 43, 9, 21, 21), "ruins"),
    "mystic": ((49, 37, 66, 49, 38, 71), "obelisk"),
}
BIOMES = tuple(_PROFILES)
LANDMARKS = ("grove", "spring", "peak", "ruins", "oasis", "obelisk")
_SEED = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", re.ASCII)
_WALKABLE = frozenset(".=")
_STEPS = ((1, 0), (0, 1), (-1, 0), (0, -1))
_MASK = 0xffffffff


@dataclass(frozen=True, slots=True)
class Region:
    id: str
    path: str
    x: int
    y: int
    width: int
    height: int

    @property
    def center(self) -> tuple[int, int]:
        # A center of a constituent chunk is always reachable.
        return (self.x + self.width // (2 * CHUNK_SIZE) * CHUNK_SIZE + CHUNK_SIZE // 2,
                self.y + self.height // (2 * CHUNK_SIZE) * CHUNK_SIZE + CHUNK_SIZE // 2)

    def public(self) -> dict:
        x, y = self.center
        return {"id": self.id, "path": self.path, "x": self.x, "y": self.y,
                "width": self.width, "height": self.height, "center": {"x": x, "y": y}}


@dataclass(frozen=True, slots=True)
class Chunk:
    id: str
    region_id: str
    x: int
    y: int
    tiles: tuple[str, ...]
    biome: str
    landmark: tuple[str, int, int] | None = None

    width = height = CHUNK_SIZE

    def public(self) -> dict:
        result = {"id": self.id, "regionId": self.region_id, "x": self.x, "y": self.y,
                  "width": self.width, "height": self.height, "tiles": list(self.tiles),
                  "biome": self.biome}
        if self.landmark:
            kind, x, y = self.landmark
            result["landmark"] = {"kind": kind, "x": x, "y": y}
        return result


def validate_dna(proposed: object) -> dict:
    """Reject extra keys, compounds, URLs, markup, controls, and coercion."""
    keys = {"version", "biome", "landmark", *DNA_FIELDS}
    if not isinstance(proposed, dict) or set(proposed) not in (keys, keys | {"motif"}):
        raise ValueError("Invalid World DNA fields")
    if type(proposed["version"]) is not int or proposed["version"] != VERSION:
        raise ValueError("Unsupported World DNA version")
    for field in ("biome", "landmark"):
        if not isinstance(proposed[field], str) or proposed[field] not in (
            BIOMES if field == "biome" else LANDMARKS
        ):
            raise ValueError("Invalid World DNA enum")
    if any(type(proposed[k]) is not int or not 0 <= proposed[k] <= 100 for k in DNA_FIELDS):
        raise ValueError("Invalid World DNA trait")
    result = proposed.copy()
    if "motif" in result:
        motif = result["motif"]
        if not isinstance(motif, str) or not 1 <= len(motif) <= 48:
            raise ValueError("Invalid World DNA motif")
        if any(c not in " ,-'’" and unicodedata.category(c)[0] not in "LMN" for c in motif):
            raise ValueError("Unsafe World DNA motif")
        motif = unicodedata.normalize("NFC", motif.strip())
        if not motif or not any(c.isalnum() for c in motif):
            raise ValueError("Empty World DNA motif")
        result["motif"] = motif
    return result


def _partition(x, y, w, h, ancestry, depth, choose):
    # Lengths are in chunks. 8→5+3; 5→3+2; the minimum side is two.
    longest = max(w, h)
    if depth >= MAX_DEPTH or longest < 5:
        yield ancestry, x, y, w, h
        return
    split_x = w > h or (w == h and (depth == 0 or choose(ancestry) & 1 == 0))
    left, right = {8: (5, 3), 5: (3, 2)}[longest]
    if choose(ancestry) & 2:
        left, right = right, left
    if split_x:
        yield from _partition(x, y, left, h, ancestry + "/x0", depth + 1, choose)
        yield from _partition(x + left, y, right, h, ancestry + "/x1", depth + 1, choose)
    else:
        yield from _partition(x, y, w, left, ancestry + "/y0", depth + 1, choose)
        yield from _partition(x, y + left, w, right, ancestry + "/y1", depth + 1, choose)


def _clamp(value: int, low: int = 0, high: int = 100) -> int:
    return min(high, max(low, value))


def _smooth(percent: int) -> int:
    # Cubic smoothstep with integer rounding.
    return percent * percent * (300 - 2 * percent) // 10_000


class Evolution:
    """Immutable committed overlays, with strictly bounded rendered-chunk LRU."""

    def __init__(self, seed: str, cache_size: int = DEFAULT_CACHE_SIZE) -> None:
        if not isinstance(seed, str) or not _SEED.fullmatch(seed):
            raise ValueError("Invalid Evolution seed")
        if type(cache_size) is not int or not 1 <= cache_size <= MAX_CACHE_SIZE:
            raise ValueError("Invalid Evolution cache size")
        self._seed = seed
        self._salt = int.from_bytes(self._digest("noise", "")[:4], "big")
        self._regions = tuple(
            Region(self._digest("region", path).hex(), path, x * CHUNK_SIZE,
                   y * CHUNK_SIZE, w * CHUNK_SIZE, h * CHUNK_SIZE)
            for path, x, y, w, h in _partition(ORIGIN_X // CHUNK_SIZE, 0, 8, 8,
                                             "frontier", 0,
                                             lambda path: self._digest("partition", path)[0])
        )
        self._by_id = {r.id: r for r in self._regions}
        self._by_chunk = {(x, y): region for region in self._regions
                          for y in range(region.y, region.y + region.height, CHUNK_SIZE)
                          for x in range(region.x, region.x + region.width, CHUNK_SIZE)}
        self._order = {r.id: idx for idx, r in enumerate(self._regions)}
        biomes = sorted(BIOMES, key=lambda biome: self._digest("profile-order", biome))
        self._baselines = {r.id: self._profile(r, biome) for r, biome in zip(self._regions, biomes)}
        # Coarse generation-free references are initialized on first proposal
        # only; idle instances do not inspect any terrain or allocate chunks.
        self._baselines_coarse = {}
        self._committed: dict[str, dict] = {}
        self._capacity = cache_size
        self._cache: OrderedDict[tuple[int, int], Chunk] = OrderedDict()
        self._lock = RLock()

    @property
    def version(self) -> int:
        return VERSION

    @property
    def seed(self) -> str:
        return self._seed

    @property
    def regions(self) -> tuple[Region, ...]:
        return self._regions

    @property
    def cached_count(self) -> int:
        with self._lock:
            return len(self._cache)

    def _digest(self, purpose: str, value: str) -> bytes:
        return sha256(f"xlop-evolution\0{VERSION}\0{self._seed}\0{purpose}\0{value}".encode()).digest()

    def _require(self, region: Region) -> Region:
        if not isinstance(region, Region) or self._by_id.get(region.id) != region:
            raise ValueError("Unknown Evolution region")
        return region

    def region_at(self, x: int, y: int) -> Region | None:
        if (type(x) is not int or type(y) is not int or not ORIGIN_X <= x < WIDTH or not 0 <= y < HEIGHT):
            return None
        return self._by_chunk.get((x // CHUNK_SIZE * CHUNK_SIZE, y // CHUNK_SIZE * CHUNK_SIZE))

    def _profile(self, region: Region, biome: str) -> dict:
        traits, landmark = _PROFILES[biome]
        noise = self._digest("profile", region.path)
        return {"version": VERSION, "biome": biome, "landmark": landmark,
                **{field: _clamp(value + noise[i] % 17 - 8)
                   for i, (field, value) in enumerate(zip(DNA_FIELDS, traits))}}

    def fallback(self, region: Region) -> dict:
        return self._baselines[self._require(region).id].copy()

    def dna(self, region: Region) -> dict | None:
        with self._lock:
            stored = self._committed.get(self._require(region).id)
            return stored.copy() if stored is not None else None

    def commit(self, region: Region, dna: dict) -> None:
        region = self._require(region)
        clean = validate_dna(dna)
        with self._lock:
            previous = self._committed.get(region.id)
            if previous is not None and previous != clean:
                raise ValueError("Committed World DNA is immutable")
            self._committed[region.id] = clean

    def landmark(self, region: Region, dna: dict) -> tuple[str, int, int]:
        r = self._require(region)
        name = dna["landmark"]
        pick = self._digest("landmark", f"{r.path}/{name}")
        return (name, r.x + pick[0] % (r.width // CHUNK_SIZE) * CHUNK_SIZE + CHUNK_SIZE // 2,
                r.y + pick[1] % (r.height // CHUNK_SIZE) * CHUNK_SIZE + CHUNK_SIZE // 2)

    def _coarse(self, region: Region, dna: dict):
        # A projection in normalized coordinates, not full tile generation.
        n = 6
        terrain = tuple(self._terrain(region.x + (2 * col + 1) * region.width // (2 * n),
                                      region.y + (2 * row + 1) * region.height // (2 * n),
                                      region, dna)
                        for row in range(n) for col in range(n))
        kind, x, y = self.landmark(region, dna)
        landmark = kind, (x - region.x) * n // region.width, (y - region.y) * n // region.height
        return terrain, landmark

    @staticmethod
    def _similarity(a: dict, b: dict, signature_a, signature_b) -> float:
        tiles_a, landmark_a = signature_a
        tiles_b, landmark_b = signature_b
        same_biome = a["biome"] == b["biome"]
        landmark = (int(landmark_a[0] == landmark_b[0]) + int(landmark_a[1:] == landmark_b[1:])) / 2
        if same_biome and signature_a == signature_b:
            return 1.0  # exact normalized terrain fingerprint
        composition_a, composition_b = Counter(tiles_a), Counter(tiles_b)
        composition = sum((composition_a & composition_b).values()) / len(tiles_a)
        arrangement = sum(x == y for x, y in zip(tiles_a, tiles_b)) / len(tiles_a)
        traits = 1 - sum(abs(a[k] - b[k]) for k in DNA_FIELDS) / (100 * len(DNA_FIELDS))
        return .32 * same_biome + .25 * traits + .18 * composition + .17 * arrangement + .08 * landmark

    def similarity(self, left: Region, a: dict, right: Region, b: dict) -> float:
        """Normalized composition, arrangement, water/elevation/vegetation and landmarks."""
        left, right = self._require(left), self._require(right)
        a, b = validate_dna(a), validate_dna(b)
        return self._similarity(a, b, self._coarse(left, a), self._coarse(right, b))

    def _overlaps_originality(self, region: Region, dna: dict) -> bool:
        coarse = self._coarse(region, dna)
        for other in self._regions:
            if other.id == region.id:
                continue
            with self._lock:
                if other.id not in self._baselines_coarse:
                    self._baselines_coarse[other.id] = self._coarse(other, self._baselines[other.id])
                reference = self._baselines_coarse[other.id]
            if self._similarity(dna, self._baselines[other.id], coarse, reference) >= SIMILARITY_THRESHOLD:
                return True
        return False

    def prepare(self, region: Region, proposed: dict | None) -> dict:
        """Return validated canonical DNA or reject an unsuitable proposal.

        Compare to up to six fixed seeded exemplars instead of previously
        loaded regions. That makes fallback and the novelty decision stable
        under different discovery/concurrency orders. Four protected palettes
        preserve minimum diversity. Try one deterministic variation before
        declining the model suggestion.
        """
        region = self._require(region)
        baseline = self.fallback(region)
        if proposed is None:
            return baseline
        original = validate_dna(proposed)
        candidate = original.copy()
        if self._order[region.id] < 4:
            candidate["biome"] = baseline["biome"]
        nominal = self._profile(region, candidate["biome"])
        for field in DNA_FIELDS:
            candidate[field] = _clamp(candidate[field], max(0, nominal[field] - 25),
                                      min(100, nominal[field] + 25))
        if not self._overlaps_originality(region, candidate):
            return candidate
        alternative = baseline.copy()
        if "motif" in original:
            alternative["motif"] = original["motif"]
        for field in DNA_FIELDS:
            alternative[field] = (2 * baseline[field] + candidate[field]) // 3
        if not self._overlaps_originality(region, alternative):
            return alternative
        raise ValueError("World DNA is too similar to a seeded reference")

    def _hash(self, x: int, y: int, axis: int) -> int:
        # Fixed 32-bit avalanche with fixed domain tags, independent of Python's
        # per-process hash salts and faster than hashing each tile cryptographically.
        value = (self._salt ^ (x * 0x9E3779B1) ^ (y * 0x85EBCA77) ^ (axis * 0x27D4EB2D)) & _MASK
        value = ((value ^ (value >> 16)) * 0x7FEB352D) & _MASK
        value = ((value ^ (value >> 15)) * 0x846CA68B) & _MASK
        return value ^ (value >> 16)

    def _field(self, x: int, y: int, size: int, axis: int) -> int:
        i, rx = divmod(x, size)
        j, ry = divmod(y, size)
        u, v = _smooth(rx * 100 // size), _smooth(ry * 100 // size)
        a, b = self._hash(i, j, axis) % 101, self._hash(i + 1, j, axis) % 101
        c, d = self._hash(i, j + 1, axis) % 101, self._hash(i + 1, j + 1, axis) % 101
        return ((a * (100 - u) + b * u) * (100 - v) +
                (c * (100 - u) + d * u) * v) // 10_000

    def _terrain(self, x: int, y: int, r: Region, dna: dict) -> str:
        elevation = (3 * self._field(x, y, 19, 1) + self._field(x, y, 7, 2)) // 4
        moisture = (3 * self._field(x, y, 17, 3) + self._field(x, y, 9, 4)) // 4
        rough = self._field(x, y, 8, 5)
        height = (elevation * (100 + dna["roughness"] // 2) // 100
                  + (dna["elevation"] - 50) // 2 + (rough - 50) // 5)
        cover = (moisture + dna["humidity"] // 3
                 + dna["vegetation"] // 2 - (dna["temperature"] - 50) // 7)
        water = dna["water"]
        biome = dna["biome"]

        if biome in {"wetland", "mystic"}:
            winding = (self._field(x, r.y + r.height // 2, 13, 6) - 50) * r.height // 170
            river = r.y + r.height // 2 + winding
            width = max(1, water // 20 - 1)
            if abs(y - river) <= width and (biome == "wetland" or moisture > 38):
                return "~"
        if height < 12 + water // 4 and moisture > 35 + (100 - water) // 4:
            return "~"
        if biome == "desert":
            if dna["landmark"] == "oasis":
                _, center_x, center_y = self.landmark(r, dna)
                if (x - center_x + 3) ** 2 + (y - center_y + 3) ** 2 <= 3 + water // 6:
                    return "~"
            return "#" if height + rough // 4 > 72 or (abs(height - 58) < 3 and rough > 52) else "."
        if biome in {"mountain", "snow"}:
            if height > (80 if biome == "mountain" else 83):
                return "#"
            if biome == "snow" and cover > 102:
                return "T"
            return "."
        tree_threshold = {"forest": 99, "wetland": 115, "mystic": 100, "meadow": 102}[biome]
        if biome == "mystic" and height > 92 and rough > 53:
            return "#"
        return "T" if cover > tree_threshold else "."

    @staticmethod
    def _connect_path(cells, start, end, *, horizontal_first) -> None:
        x, y = start
        ex, ey = end
        points = [(x, y)]
        if horizontal_first:
            while x != ex:
                x += 1 if x < ex else -1
                points.append((x, y))
        while y != ey:
            y += 1 if y < ey else -1
            points.append((x, y))
        while x != ex:
            x += 1 if x < ex else -1
            points.append((x, y))
        for col, row in points:
            # Paths through open terrain are not all straight painted grids.
            # Only bridge/obstacle corrections add a visible path tile.
            if cells[row][col] not in _WALKABLE:
                cells[row][col] = "="

    def _generate(self, x: int, y: int, region: Region, dna: dict) -> Chunk:
        n = CHUNK_SIZE
        cells = [[self._terrain(x + col, y + row, region, dna) for col in range(n)] for row in range(n)]
        center = (n // 2, n // 2)
        paths = []
        if x > ORIGIN_X:
            paths.append(((0, 2 + self._hash(x, y, 7) % 4), True))
        if y == 8 and x == ORIGIN_X:
            paths.append(((0, GATEWAY[1] - y), True))
        if x + n < WIDTH:
            paths.append(((n - 1, 2 + self._hash(x + n, y, 7) % 4), True))
        if y > 0:
            paths.append(((2 + self._hash(x, y, 8) % 4, 0), False))
        if y + n < HEIGHT:
            paths.append(((2 + self._hash(x, y + n, 8) % 4, n - 1), False))
        for edge, across in paths:
            self._connect_path(cells, edge, center, horizontal_first=across)
        # Disconnected pockets do not look like legitimate walking routes.
        seen, pending = {center}, deque([center])
        while pending:
            col, row = pending.popleft()
            for dx, dy in _STEPS:
                u, v = col + dx, row + dy
                if 0 <= u < n and 0 <= v < n and (u, v) not in seen and cells[v][u] in _WALKABLE:
                    seen.add((u, v))
                    pending.append((u, v))
        barrier = "#" if dna["biome"] in {"mountain", "snow", "desert"} else "T"
        for row in range(n):
            for col in range(n):
                if (col, row) not in seen and cells[row][col] in _WALKABLE:
                    cells[row][col] = barrier
        landmark = self.landmark(region, dna)
        return Chunk(self._digest("chunk", f"{region.path}/{x}/{y}").hex(), region.id, x, y,
                     tuple("".join(row) for row in cells), dna["biome"],
                     landmark if (x + center[0], y + center[1]) == landmark[1:] else None)

    def chunk_at(self, x: int, y: int) -> Chunk | None:
        region = self.region_at(x, y)
        if region is None:
            return None
        key = (x // CHUNK_SIZE * CHUNK_SIZE, y // CHUNK_SIZE * CHUNK_SIZE)
        with self._lock:
            dna = self._committed.get(region.id)
            if dna is None:
                return None
            chunk = self._cache.get(key)
            if chunk is None:
                chunk = self._generate(*key, region, dna)
                self._cache[key] = chunk
            self._cache.move_to_end(key)
            if len(self._cache) > self._capacity:
                self._cache.popitem(last=False)
            return chunk

    def passable(self, x: int, y: int) -> bool:
        chunk = self.chunk_at(x, y)
        return chunk is not None and chunk.tiles[y - chunk.y][x - chunk.x] in _WALKABLE
