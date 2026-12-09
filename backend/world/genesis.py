"""Genesis v1: bounded, lazy, deterministic space east of Gemma Village.

The village is not generated. Its coordinates and authored tiles are owned by
map_data; the only connection is the east gateway on the shared GATE_Y road.
"""
from collections import OrderedDict, deque
from dataclasses import dataclass
from hashlib import sha256
import re
from threading import RLock

VILLAGE_WIDTH = 30
WIDTH = 64
HEIGHT = 20
GATE_Y = 11
GENERATOR_VERSION = 1
DEFAULT_CACHE_SIZE = 3
MAX_CACHE_SIZE = 16
FIBONACCI = (1, 2, 3, 5, 8, 13, 21, 34)
MAX_DEPTH = 2
MIN_WIDTH = 5

_SEED = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", re.ASCII)
_WALKABLE = frozenset(".=")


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
        """Representative position (always on the traversable spine)."""
        return self.x + self.width // 2, GATE_Y

    def public(self) -> dict:
        x, y = self.center
        return {"id": self.id, "path": self.path, "x": self.x, "y": self.y,
                "width": self.width, "height": self.height,
                "center": {"x": x, "y": y}}


@dataclass(frozen=True, slots=True)
class Chunk(Region):
    tiles: tuple[str, ...]

    def public(self) -> dict:
        return Region.public(self) | {"tiles": list(self.tiles)}


def _partition(x: int, index: int, depth: int, path: str):
    """Split an integer interval into consecutive Fibonacci children."""
    width = FIBONACCI[index]
    if depth >= MAX_DEPTH or index < 2 or FIBONACCI[index - 2] < MIN_WIDTH:
        yield path, x, width
        return
    left = FIBONACCI[index - 1]
    yield from _partition(x, index - 1, depth + 1, path + "/0")
    yield from _partition(x + left, index - 2, depth + 1, path + "/1")


class Genesis:
    """One seed/version pair with a bounded, thread-safe tile cache."""

    def __init__(
        self, seed: str, version: int = GENERATOR_VERSION,
        cache_size: int = DEFAULT_CACHE_SIZE,
    ) -> None:
        if not isinstance(seed, str) or not _SEED.fullmatch(seed):
            raise ValueError("Invalid Genesis seed")
        if type(version) is not int or version != GENERATOR_VERSION:
            raise ValueError("Unsupported Genesis generator version")
        if type(cache_size) is not int or not 1 <= cache_size <= MAX_CACHE_SIZE:
            raise ValueError("Invalid Genesis cache size")
        self._seed = seed
        self._version = version
        self._capacity = cache_size
        self._cache: OrderedDict[str, Chunk] = OrderedDict()
        self._lock = RLock()
        self._regions = tuple(
            Region(self._digest("region", path).hex(), path, x, 0, width, HEIGHT)
            for path, x, width in _partition(VILLAGE_WIDTH, len(FIBONACCI) - 1, 0, "east")
        )

    @property
    def seed(self) -> str:
        return self._seed

    @property
    def version(self) -> int:
        return self._version

    @property
    def regions(self) -> tuple[Region, ...]:
        """Read-only geography metadata; accessing this never generates tiles."""
        return self._regions

    @property
    def cached_count(self) -> int:
        with self._lock:
            return len(self._cache)

    def region_at(self, x: int, y: int) -> Region | None:
        if (type(x) is not int or type(y) is not int
                or not VILLAGE_WIDTH <= x < WIDTH or not 0 <= y < HEIGHT):
            return None
        return next((r for r in self._regions if r.x <= x < r.x + r.width), None)

    def chunk_at(self, x: int, y: int) -> Chunk | None:
        region = self.region_at(x, y)
        if region is None:
            return None
        with self._lock:
            hit = self._cache.get(region.id)
            if hit is None:
                hit = self._generate(region)
                self._cache[region.id] = hit
                if len(self._cache) > self._capacity:
                    self._cache.popitem(last=False)
            else:
                self._cache.move_to_end(region.id)
            return hit

    def passable(self, x: int, y: int) -> bool:
        region = self.chunk_at(x, y)
        return region is not None and region.tiles[y - region.y][x - region.x] in _WALKABLE

    def _digest(self, purpose: str, value: str) -> bytes:
        # Seed validation and fixed generated paths make NUL a safe separator.
        return sha256(f"xlop-genesis\0{self._version}\0{self._seed}\0{purpose}\0{value}".encode()).digest()

    def _generate(self, region: Region) -> Chunk:
        width, height = region.width, region.height
        cells = [["#"] * width for _ in range(height)]
        for y in range(1, height - 1):
            for col in range(width):
                x = region.x + col
                if x == WIDTH - 1:
                    continue
                if y == GATE_Y:
                    cells[y][col] = "="
                elif 0 < col < width - 1:
                    # Obstacles vary by seed, but boundary traversability does not.
                    sample = self._digest("terrain", f"{x},{y}")[0]
                    cells[y][col] = "~" if sample < 14 else "T" if sample < 55 else "."

        connected = {(col, GATE_Y) for col in range(width) if cells[GATE_Y][col] == "="}
        queue = deque(sorted(connected))
        while queue:
            col, row = queue.popleft()
            for u, v in ((col - 1, row), (col + 1, row), (col, row - 1), (col, row + 1)):
                if (0 <= u < width and 0 <= v < height
                        and (u, v) not in connected and cells[v][u] in _WALKABLE):
                    connected.add((u, v))
                    queue.append((u, v))
        # Remove disconnected pockets without changing crossings or obstacles.
        for y, row in enumerate(cells):
            for col, tile in enumerate(row):
                if tile in _WALKABLE and (col, y) not in connected:
                    cells[y][col] = "T"
        return Chunk(region.id, region.path, region.x, region.y, width, height,
                     tuple("".join(row) for row in cells))
