"""Canonical tile map. No user action can mutate this server-owned layout."""
from dataclasses import dataclass, replace
import json
from pathlib import Path
from typing import Any

from .planet import PlanetDNA, contains

WALKABLE = frozenset(".=")
# Source centers are known walkable on the pinned legacy maps. The gap is
# intentional: no legacy tile, region boundary or saved coordinate is moved.
INFINITE_GATEWAYS = (
    (6, 11, -1, 0, -1, 11),
    (14, 1, 0, -1, 14, -1),
    (76, 60, 0, 1, 76, 64),
    (124, 60, 1, 0, 128, 60),
)
_INFINITE_EDGES = {(x, y, dx, dy): (tx, ty) for x, y, dx, dy, tx, ty in INFINITE_GATEWAYS}
_INFINITE_EDGES.update({(tx, ty, -dx, -dy): (x, y) for x, y, dx, dy, tx, ty in INFINITE_GATEWAYS})


def core_coordinate(x: int, y: int) -> bool:
    return 0 <= x < 128 and 0 <= y < 64
DEFAULT_WORLD_PATH = Path(__file__).resolve().parents[2] / "shared" / "world.json"


@dataclass(frozen=True)
class WorldMap:
    data: dict[str, Any]
    tiles: tuple[str, ...]
    width: int
    height: int
    spawn: tuple[int, int]

    genesis: Any = None
    evolution: Any = None
    infinite: Any = None
    planet: PlanetDNA | None = None

    @property
    def id(self) -> str:
        return self.data["id"]

    def passable(self, x: int, y: int) -> bool:
        if self.planet is not None and not contains(x, y):
            return False
        if self.infinite is not None and not core_coordinate(x, y):
            return self.infinite.passable(x, y)
        if 0 <= x < self.width and 0 <= y < self.height:
            return self.tiles[y][x] in WALKABLE
        if self.evolution is not None and x >= 64:
            return self.evolution.passable(x, y)
        return self.genesis is not None and self.genesis.passable(x, y)

    def with_evolution(self, engine):
        if self.genesis is None:
            raise ValueError("Evolution requires the original Genesis terrain")
        return replace(self, evolution=engine)

    def with_infinite(self, engine):
        if self.evolution is None:
            raise ValueError("Infinite Genesis requires preserved Evolution")
        return replace(self, infinite=engine)

    def with_planet(self, planet: PlanetDNA):
        return replace(self, planet=planet)

    def target(self, x, y, dx, dy, *, evolve=True, infinite=False):
        if self.planet is not None and (
            not contains(x, y) or type(dx) is not int or type(dy) is not int
            or abs(dx) + abs(dy) != 1 or not contains(x + dx, y + dy)
        ):
            return x, y
        # The immutable 0.4 boundary tile at x=63 is not redrawn or walked on.
        # The gateway is an explicit reversible edge in the movement graph.
        if self.evolution is not None and evolve and y == 11 and dy == 0:
            if x == 62 and dx == 1:
                return 64, 11
            if x == 64 and dx == -1:
                return 62, 11
        next_x, next_y = x + dx, y + dy
        if self.infinite is not None:
            if infinite:
                edge = _INFINITE_EDGES.get((x, y, dx, dy))
                if edge is not None:
                    return edge
            was_core = core_coordinate(x, y)
            in_core = core_coordinate(next_x, next_y)
            if (not infinite and not in_core) or (infinite and was_core != in_core):
                return x, y  # Explicit gateways are the only boundary transitions.
        return next_x, next_y

    def with_genesis(self, engine):
        from .genesis import GATE_Y, HEIGHT, VILLAGE_WIDTH
        if self.id != "gemma-village" or (self.width, self.height) != (VILLAGE_WIDTH, HEIGHT):
            return self
        if not self.passable(self.width - 2, GATE_Y):
            raise ValueError("Genesis exit is not connected to the base map")
        rows = list(self.tiles)
        rows[GATE_Y] = rows[GATE_Y][:-1] + "="
        return replace(self, tiles=tuple(rows), genesis=engine)

    def payload(self, expanded: bool, evolve: bool = False, infinite: bool = False):
        if not expanded or self.genesis is None:
            return self.data
        from .genesis import WIDTH, HEIGHT
        extra = {}
        if evolve and self.evolution:
            from .evolution import WIDTH as EVO_WIDTH, HEIGHT as EVO_HEIGHT
            WIDTH, HEIGHT = EVO_WIDTH, EVO_HEIGHT
            extra = {"evolution": True, "gateway": {"x": 62, "y": 11}}
        if infinite and self.infinite:
            extra |= {"infinite": self.infinite.bounds,
                      "gateways": [dict(zip(("x", "y", "dx", "dy", "toX", "toY"), edge))
                                   for edge in INFINITE_GATEWAYS]}
        return self.data | {"tiles": list(self.tiles), "genesis": {"width": WIDTH, "height": HEIGHT}} | extra


def load_world(path: Path) -> WorldMap:
    data = json.loads(path.read_text(encoding="utf-8"))
    width, height, size = (data[key] for key in ("width", "height", "tileSize"))
    if any(type(n) is not int or not 3 <= n <= 256 for n in (width, height, size)):
        raise ValueError("Invalid map dimensions or tile size")
    if any(not isinstance(data.get(key), str) or not data[key] for key in ("id", "name")):
        raise ValueError("Missing world identity")
    tiles = tuple(data["tiles"])
    if len(tiles) != height or any(
        not isinstance(row, str) or len(row) != width or set(row) - set("#T~.=")
        for row in tiles
    ):
        raise ValueError("Invalid world tile layout")
    if (tiles[0] != "#" * width or tiles[-1] != "#" * width
            or any(row[0] != "#" or row[-1] != "#" for row in tiles)):
        raise ValueError("The world must have a closed collision boundary")
    spawn = (data["spawn"]["x"], data["spawn"]["y"])
    world = WorldMap(data, tiles, width, height, spawn)
    for position in (data["spawn"], data["mayor"], data["sign"]):
        x, y = position["x"], position["y"]
        if (type(x) is not int or type(y) is not int
                or not (0 <= x < width and 0 <= y < height)):
            raise ValueError("Invalid map landmark coordinate")
    if not world.passable(*spawn):
        raise ValueError("Spawn is not passable")
    return world
