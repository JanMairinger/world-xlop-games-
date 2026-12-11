"""Genesis v3: a lazy signed atlas that never occupies the 0.4/0.5 reserve.

Logical cells are 32×32. Signed sectors group 4×4 logical cells; floor division
makes paths canonical at negative coordinates too. Terrain and collision use
independent 8×8 chunks. Only committed World DNA (the existing schema v2) may
materialize terrain. The world is bounded by an operator-configured radius.
"""
from collections import OrderedDict, deque
from dataclasses import dataclass
from hashlib import sha256
import re
from threading import RLock

from .evolution import (BIOMES, CHUNK_SIZE, DNA_FIELDS, SIMILARITY_THRESHOLD,
                        Chunk, Evolution, Region, _clamp, validate_dna)

from .planet import contains, contains_rect

VERSION = 3
REGION_SIZE = 32
SECTOR_CELLS = 4
LEGACY_WIDTH, LEGACY_HEIGHT = 128, 64
DEFAULT_RADIUS, MAX_RADIUS = 2, 4
DEFAULT_CACHE_SIZE, MAX_CACHE_SIZE = 12, 32
PORTAL_TARGETS = ((-1, 11), (14, -1), (76, 64), (128, 60))
_WALKABLE = frozenset(".=")
_STEPS = ((1, 0), (0, 1), (-1, 0), (0, -1))
_SEED = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", re.ASCII)
_PATH = re.compile(r"outer/s(-?[0-9]{1,2})_(-?[0-9]{1,2})/r([0-3])_([0-3])", re.ASCII)
# All references are inside radius 1, so changing the operating radius cannot
# affect a proposed DNA decision or the bytes of a committed region.
_REFERENCES = ((-1, 0), (0, -1), (2, 2), (4, 1), (-1, 1), (2, -1), (4, 0))


@dataclass(frozen=True, slots=True)
class InfiniteChunk(Chunk):
    def public(self) -> dict:
        return Chunk.public(self) | {"version": VERSION}


class Infinite(Evolution):
    """Reuse stable coherent terrain primitives, not Evolution's old topology."""

    def __init__(self, seed: str, radius: int = DEFAULT_RADIUS, cache_size: int = DEFAULT_CACHE_SIZE) -> None:
        if not isinstance(seed, str) or not _SEED.fullmatch(seed):
            raise ValueError("Invalid Infinite seed")
        if type(radius) is not int or not 1 <= radius <= MAX_RADIUS:
            raise ValueError("Invalid Infinite radius")
        if type(cache_size) is not int or not 1 <= cache_size <= MAX_CACHE_SIZE:
            raise ValueError("Invalid Infinite cache size")
        self._seed = seed
        self._radius = radius
        self._salt = int.from_bytes(self._digest("noise", "")[:4], "big")
        self._palette = tuple(sorted(BIOMES, key=lambda biome: self._digest("palette", biome)))
        self._committed: dict[str, dict] = {}
        self._known: dict[str, Region] = {}
        self._cache = OrderedDict()
        self._descriptors = OrderedDict()
        self._baselines_coarse = {}
        self._capacity = cache_size
        self._lock = RLock()
        self.dream = None

    @property
    def version(self) -> int:
        return VERSION

    @property
    def bounds(self) -> dict[str, int]:
        extra = self._radius * REGION_SIZE
        return {"minX": -extra, "minY": -extra, "width": LEGACY_WIDTH + 2 * extra,
                "height": LEGACY_HEIGHT + 2 * extra}

    @property
    def regions(self) -> tuple[Region, ...]:
        """Only committed region descriptors, never the whole possible map."""
        with self._lock:
            return tuple(sorted(self._known.values(), key=lambda r: (r.y, r.x)))

    @property
    def committed_count(self) -> int:
        with self._lock:
            return len(self._committed)

    @staticmethod
    def _allowed(cx: int, cy: int, radius: int) -> bool:
        return (-radius <= cx < LEGACY_WIDTH // REGION_SIZE + radius
                and -radius <= cy < LEGACY_HEIGHT // REGION_SIZE + radius
                and not (0 <= cx < LEGACY_WIDTH // REGION_SIZE
                         and 0 <= cy < LEGACY_HEIGHT // REGION_SIZE))

    def _digest(self, purpose: str, value: str) -> bytes:
        return sha256(f"xlop-infinite\0{VERSION}\0{self._seed}\0{purpose}\0{value}".encode()).digest()

    def region_at_cell(self, cx: int, cy: int) -> Region | None:
        if type(cx) is not int or type(cy) is not int or not self._allowed(cx, cy, self._radius):
            return None
        if not contains_rect(cx * REGION_SIZE, cy * REGION_SIZE, REGION_SIZE, REGION_SIZE):
            return None
        slot = cx, cy
        with self._lock:
            region = self._descriptors.get(slot)
            if region is None:
                sx, rx = divmod(cx, SECTOR_CELLS)
                sy, ry = divmod(cy, SECTOR_CELLS)
                path = f"outer/s{sx}_{sy}/r{rx}_{ry}"
                region = Region(self._digest("region", path).hex(), path,
                                cx * REGION_SIZE, cy * REGION_SIZE, REGION_SIZE, REGION_SIZE)
                self._descriptors[slot] = region
            self._descriptors.move_to_end(slot)
            if len(self._descriptors) > 24:
                self._descriptors.popitem(last=False)
            return region

    def region_at(self, x: int, y: int) -> Region | None:
        if not contains(x, y):
            return None
        return self.region_at_cell(x // REGION_SIZE, y // REGION_SIZE)

    def resolve(self, path: str) -> Region | None:
        match = _PATH.fullmatch(path) if isinstance(path, str) else None
        if not match:
            return None
        sx, sy, rx, ry = map(int, match.groups())
        region = self.region_at_cell(sx * SECTOR_CELLS + rx, sy * SECTOR_CELLS + ry)
        return region if region and region.path == path else None

    def _require(self, region: Region) -> Region:
        if not isinstance(region, Region) or self.region_at(region.x, region.y) != region:
            raise ValueError("Unknown Infinite region")
        return region

    @staticmethod
    def _slot(region: Region) -> tuple[int, int]:
        return region.x // REGION_SIZE, region.y // REGION_SIZE

    def fallback(self, region: Region) -> dict:
        cx, cy = slot = self._slot(self._require(region))
        rank = _REFERENCES.index(slot) if slot in _REFERENCES else (cx + 2 * cy) % len(BIOMES)
        return self._profile(region, self._palette[rank])

    def commit(self, region: Region, dna: dict) -> None:
        region = self._require(region)
        with self._lock:
            super().commit(region, dna)
            self._known[region.id] = region

    def _overlaps_originality(self, region: Region, dna: dict) -> bool:
        signature = self._coarse(region, dna)
        compared = 0
        for slot in _REFERENCES:
            other = self.region_at_cell(*slot)
            if other.id == region.id or compared == 6:
                continue
            reference = self.fallback(other)
            with self._lock:
                if slot not in self._baselines_coarse:
                    self._baselines_coarse[slot] = self._coarse(other, reference)
                shape = self._baselines_coarse[slot]
            compared += 1
            if self._similarity(dna, reference, signature, shape) >= SIMILARITY_THRESHOLD:
                return True
        return False

    def prepare(self, region: Region, proposed: dict | None) -> dict:
        base = self.fallback(region)
        if proposed is None:
            return base
        clean = validate_dna(proposed)
        if self._slot(region) in _REFERENCES[:len(PORTAL_TARGETS)]:
            clean["biome"] = base["biome"]
        nominal = self._profile(region, clean["biome"])
        for field in DNA_FIELDS:
            clean[field] = _clamp(clean[field], max(0, nominal[field] - 25), min(100, nominal[field] + 25))
        if not self._overlaps_originality(region, clean):
            return clean
        alternative = base | ({"motif": clean["motif"]} if "motif" in clean else {})
        if not self._overlaps_originality(region, alternative):
            return alternative
        raise ValueError("Infinite DNA is too similar to a reference")

    @classmethod
    def _possible(cls, x: int, y: int) -> bool:
        # Fixed maximum rather than runtime radius keeps boundary terrain
        # byte-identical if an operator later expands the operating radius.
        return cls._allowed(x // REGION_SIZE, y // REGION_SIZE, MAX_RADIUS)

    def install_dream(self, land):
        with self._lock:
            self.dream = land
            for key in tuple(self._cache):
                if land.inside(*key):
                    self._cache.pop(key, None)

    def _generate(self, x: int, y: int, region: Region, dna: dict) -> InfiniteChunk:
        if self.dream and self.dream.inside(x,y):
            return self.dream.chunk(self,x,y,region)
        n = CHUNK_SIZE
        cells = [[self._terrain(x + col, y + row, region, dna) for col in range(n)] for row in range(n)]
        center = n // 2, n // 2
        paths = []
        if self._possible(x - 1, y):
            paths.append(((0, 2 + self._hash(x, y, 7) % 4), True))
        if self._possible(x + n, y):
            paths.append(((n - 1, 2 + self._hash(x+n, y, 7) % 4), True))
        if self._possible(x, y - 1):
            paths.append(((2 + self._hash(x, y, 8) % 4, 0), False))
        if self._possible(x, y + n):
            paths.append(((2 + self._hash(x, y+n, 8) % 4, n - 1), False))
        for px, py in PORTAL_TARGETS:
            if x <= px < x+n and y <= py < y+n:
                paths.append(((px-x, py-y), px in (-1, LEGACY_WIDTH)))
        # Centers are reserved even on a future isolated cap tile.
        if cells[center[1]][center[0]] not in _WALKABLE:
            cells[center[1]][center[0]] = "="
        for point, horizontal in paths:
            self._connect_path(cells, point, center, horizontal_first=horizontal)
        seen = {center}
        pending = deque([center])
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
        return InfiniteChunk(self._digest("chunk", f"{region.path}/{x}/{y}").hex(), region.id, x, y,
                             tuple("".join(row) for row in cells), dna["biome"],
                             landmark if (x + center[0], y + center[1]) == landmark[1:] else None)
