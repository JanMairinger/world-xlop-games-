"""Canonical tile map. No user action can mutate this server-owned layout."""
from dataclasses import dataclass, replace
import json
from pathlib import Path
from typing import Any

WALKABLE = frozenset(".=")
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

    @property
    def id(self) -> str:
        return self.data["id"]

    def passable(self, x: int, y: int) -> bool:
        if 0 <= x < self.width and 0 <= y < self.height:
            return self.tiles[y][x] in WALKABLE
        if self.evolution is not None and x >= 64:
            return self.evolution.passable(x, y)
        return self.genesis is not None and self.genesis.passable(x, y)

    def with_evolution(self, engine):
        if self.genesis is None:
            raise ValueError("Evolution requires the original Genesis terrain")
        return replace(self, evolution=engine)

    def target(self, x, y, dx, dy, *, evolve=True):
        # The immutable 0.4 boundary tile at x=63 is not redrawn or walked on.
        # The gateway is an explicit reversible edge in the movement graph.
        if self.evolution is not None and evolve and y == 11 and dy == 0:
            if x == 62 and dx == 1:
                return 64, 11
            if x == 64 and dx == -1:
                return 62, 11
        return x + dx, y + dy

    def with_genesis(self, engine):
        from .genesis import GATE_Y, HEIGHT, VILLAGE_WIDTH
        if self.id != "gemma-village" or (self.width, self.height) != (VILLAGE_WIDTH, HEIGHT):
            return self
        if not self.passable(self.width - 2, GATE_Y):
            raise ValueError("Genesis exit is not connected to the base map")
        rows = list(self.tiles)
        rows[GATE_Y] = rows[GATE_Y][:-1] + "="
        return replace(self, tiles=tuple(rows), genesis=engine)

    def payload(self, expanded: bool, evolve: bool = False):
        if not expanded or self.genesis is None:
            return self.data
        from .genesis import WIDTH, HEIGHT
        extra = {}
        if evolve and self.evolution:
            from .evolution import WIDTH as EVO_WIDTH, HEIGHT as EVO_HEIGHT
            WIDTH, HEIGHT = EVO_WIDTH, EVO_HEIGHT
            extra = {"evolution": True, "gateway": {"x": 62, "y": 11}}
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
