"""Echo globe B1: pure integer addressing; not wired into the live game.

Six oriented cube faces are projected onto a sphere for measurement only.
Gameplay adjacency uses integers; near a seam no floating point or allocation
proportional to the planet is needed. No storage or terrain is touched here.
"""
from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
from math import atan2, fsum, hypot, pi, tan
import re
from types import MappingProxyType
from uuid import UUID

from .planet import CIRCUMFERENCE_M, END_X, END_Y, EQUATOR_TILES, MIN_X, MIN_Y, contains

VERSION = "cube-v1"
SIDE = EQUATOR_TILES // 4
REGION = 32
CHUNK = 8
RADIUS_M = CIRCUMFERENCE_M / (2 * pi)

Vec = tuple[int, int, int]
_ADDRESS = re.compile(r"cube-v1/(px|py|nx|ny|pz|nz)/(0|[1-9][0-9]{0,5})/(0|[1-9][0-9]{0,5})", re.ASCII)


class Face(Enum):
    PX = "px"
    PY = "py"
    NX = "nx"
    NY = "ny"
    PZ = "pz"
    NZ = "nz"


class Direction(Enum):
    E = (1, 0)
    W = (-1, 0)
    N = (0, 1)
    S = (0, -1)

    @property
    def opposite(self):
        du, dv = self.value
        return Direction((-du, -dv))


# Oriented local frames (normal, positive u, positive v), all right-handed.
_FRAMES: dict[Face, tuple[Vec, Vec, Vec]] = {
    Face.PX: ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
    Face.PY: ((0, 1, 0), (-1, 0, 0), (0, 0, 1)),
    Face.NX: ((-1, 0, 0), (0, -1, 0), (0, 0, 1)),
    Face.NY: ((0, -1, 0), (1, 0, 0), (0, 0, 1)),
    Face.PZ: ((0, 0, 1), (0, 1, 0), (-1, 0, 0)),
    Face.NZ: ((0, 0, -1), (0, 1, 0), (1, 0, 0)),
}


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _neighbor_normal(frame, direction):
    _, u, v = frame
    du, dv = direction.value
    return tuple(du * x + dv * y for x, y in zip(u, v))


@dataclass(frozen=True, slots=True)
class Seam:
    face: Face
    entering_side: Direction
    reverse_index: bool


def _seams():
    faces = {frame[0]: face for face, frame in _FRAMES.items()}
    for face, frame in _FRAMES.items():
        for heading in Direction:
            target = faces[_neighbor_normal(frame, heading)]
            other = _FRAMES[target]
            back = next(d for d in Direction if _neighbor_normal(other, d) == frame[0])
            along = frame[2 if heading.value[0] else 1]
            new_along = other[2 if back.value[0] else 1]
            yield (face, heading), Seam(target, back, _dot(along, new_along) < 0)


SEAMS = MappingProxyType(dict(_seams()))  # 24 directed edges, 12 seams


@dataclass(frozen=True, slots=True)
class Tile:
    face: Face
    u: int
    v: int


@dataclass(frozen=True, slots=True)
class Step:
    tile: Tile
    heading: Direction


@dataclass(frozen=True, slots=True)
class CubeSphere:
    edge: int

    def __post_init__(self):
        if type(self.edge) is not int or not 1 <= self.edge <= SIDE:
            raise ValueError(f"Expected a grid side between 1 and {SIDE}")

    @property
    def cell_count(self):
        return 6 * self.edge * self.edge

    @property
    def equator_intervals(self):
        return 4 * self.edge

    def contains(self, tile):
        return (type(tile) is Tile and type(tile.face) is Face and type(tile.u) is int
                and type(tile.v) is int and 0 <= tile.u < self.edge and 0 <= tile.v < self.edge)

    def label(self, tile):
        if not self.contains(tile):
            raise ValueError("Invalid cube tile")
        return f"{VERSION}/{tile.face.value}/{tile.u}/{tile.v}"

    def parse(self, address):
        if type(address) is not str or len(address) > 24 or (match := _ADDRESS.fullmatch(address)) is None:
            raise ValueError("Invalid cube address")
        face, u, v = match.groups()
        tile = Tile(Face(face), int(u), int(v))
        if not self.contains(tile):
            raise ValueError("Cube address beyond the face")
        return tile

    def move(self, tile, heading):
        if not self.contains(tile) or type(heading) is not Direction:
            raise ValueError("Expected a valid tile and one cardinal direction")
        du, dv = heading.value
        u, v = tile.u + du, tile.v + dv
        if 0 <= u < self.edge and 0 <= v < self.edge:
            return Step(Tile(tile.face, u, v), heading)
        seam = SEAMS[tile.face, heading]
        i = tile.v if du else tile.u
        last = self.edge - 1
        if seam.reverse_index:
            i = last - i
        back = seam.entering_side
        if back in (Direction.E, Direction.W):
            u, v = (last if back is Direction.E else 0), i
        else:
            u, v = i, (last if back is Direction.N else 0)
        return Step(Tile(seam.face, u, v), back.opposite)

    def vertex(self, face, u, v):
        """One projected cell corner: a unit 3-vector. Used only for geometry QA."""
        if (type(face) is not Face or type(u) is not int or type(v) is not int
                or not (0 <= u <= self.edge and 0 <= v <= self.edge)):
            raise ValueError("Invalid vertex")
        a, b = (tan((2*n - self.edge) * (pi / (4*self.edge))) for n in (u, v))
        # Use the exact seam coordinate instead of tan(±pi/4) roundoff.
        a = -1. if u == 0 else 1. if u == self.edge else a
        b = -1. if v == 0 else 1. if v == self.edge else b
        n, right, up = _FRAMES[face]
        p = tuple(x + a * y + b * z for x, y, z in zip(n, right, up))
        length = hypot(*p)
        return tuple(x / length for x in p)

    def tile_metrics(self, tile):
        if not self.contains(tile):
            raise ValueError("Invalid cube tile")
        u, v = tile.u, tile.v
        corners = [self.vertex(tile.face, x, y) for x, y in ((u, v), (u+1, v), (u+1, v+1), (u, v+1))]
        edges = tuple(atan2(hypot(*_cross(a, b)), _dot(a, b)) * RADIUS_M
                      for a, b in zip(corners, corners[1:] + corners[:1]))
        a, b, c, d = corners
        area = fsum((_triangle_angle(a, b, c), _triangle_angle(a, c, d))) * RADIUS_M ** 2
        return edges, area


def _triangle_angle(a, b, c):
    # Subtract nearly equal vectors first to avoid losing tiny cell areas.
    ab = tuple(y - x for x, y in zip(a, b))
    ac = tuple(z - x for x, z in zip(a, c))
    return 2 * atan2(abs(_dot(a, _cross(ab, ac))), 1 + _dot(a, b) + _dot(b, c) + _dot(c, a))


ECHO = CubeSphere(SIDE)


@dataclass(frozen=True, slots=True)
class LegacyPoint:
    x: int
    y: int


@dataclass(frozen=True, slots=True)
class GlobalAddress:
    chunk_origin: Tile
    region_origin: Tile
    region_id: str
    geology_seed: int


@dataclass(frozen=True, slots=True)
class LegacyPatch:
    """Reserve phase A verbatim inside PX; its old IDs are never re-derived here."""
    globe: CubeSphere = ECHO

    def __post_init__(self):
        if type(self.globe) is not CubeSphere:
            raise ValueError("Expected a cube topology")
        c = self.center
        # A patch must lie on complete new regions, with room before the seams.
        if self.globe.edge % REGION or self.globe.edge < 2 * REGION or not (
            c + MIN_X >= REGION and c - END_Y >= REGION
            and c + END_X <= self.globe.edge - REGION and c - MIN_Y <= self.globe.edge - REGION
        ):
            raise ValueError("Face too small for the unchanged legacy patch")

    @property
    def center(self):
        return self.globe.edge // (2 * REGION) * REGION

    def to_cube(self, x, y):
        if not contains(x, y):
            raise ValueError("Outside the legacy chart")
        return Tile(Face.PX, self.center + x, self.center - 1 - y)

    def to_legacy(self, tile):
        if not self.globe.contains(tile):
            raise ValueError("Invalid cube tile")
        if tile.face is Face.PX:
            x, y = tile.u - self.center, self.center - 1 - tile.v
            if contains(x, y):
                return LegacyPoint(x, y)
        return None

    def resolve(self, world_id, tile):
        """Choose the old authority or exactly one deterministic new region/chunk."""
        if type(world_id) is not UUID:
            raise ValueError("Expected a canonical world UUID")
        if (old := self.to_legacy(tile)) is not None:
            return old
        region = Tile(tile.face, tile.u // REGION * REGION, tile.v // REGION * REGION)
        chunk = Tile(tile.face, tile.u // CHUNK * CHUNK, tile.v // CHUNK * CHUNK)
        key = f"xlop-planet\0{world_id.hex}\0{self.globe.edge}\0{self.globe.label(region)}".encode("ascii")
        return GlobalAddress(chunk, region, sha256(key + b"\0region").hexdigest(),
                             int.from_bytes(sha256(key + b"\0geology").digest()[:8], "big"))
