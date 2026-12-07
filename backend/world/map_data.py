"""Canonical tile map. No user action can mutate this server-owned layout."""
from dataclasses import dataclass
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

    @property
    def id(self) -> str:
        return self.data["id"]

    def passable(self, x: int, y: int) -> bool:
        return 0 <= x < self.width and 0 <= y < self.height and self.tiles[y][x] in WALKABLE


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
