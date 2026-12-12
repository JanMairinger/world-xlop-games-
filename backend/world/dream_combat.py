"""Map adapter for the existing Dream castle; no changes to terrain or progress IDs."""
from collections import deque
from hashlib import sha256

from .combat_engine import ArenaMap, CombatArena, Point, _distance
from .dream_land import DOOR, STEPS, WALK


# Each wave remains in its section; the established gates/screens still guide
# traversal. Independent authored geometries vary the openings in the screens.
COURTYARD = (30, 37)
GALLERY = (23, 28)
KEEP = (11, 21)
ANCHORS = (
    (25,33,COURTYARD), (35,34,COURTYARD), (39,32,COURTYARD), (21,31,COURTYARD),
    (20,25,GALLERY), (31,26,GALLERY), (42,25,GALLERY),
    (23,17,KEEP), (33,14,KEEP), (43,17,KEEP),
)

def inside_castle(land, x: int, y: int) -> bool:
    x, y = x-land.x, y-land.y
    return 17 <= x <= 46 and 11 <= y <= 37 and land.tiles[y][x] in WALK


def _layout(land) -> ArenaMap:
    def walkable(p: Point) -> bool:
        return inside_castle(land,*p)

    start = land.point((DOOR[0], DOOR[1] - 1))
    if not walkable(start):
        raise ValueError("Dream combat requires an open inner gate approach")
    connected, frontier = {start}, deque([start])
    while frontier:
        x, y = frontier.popleft()
        for dx, dy in STEPS:
            p = (x + dx, y + dy)
            if p not in connected and walkable(p):
                connected.add(p)
                frontier.append(p)
    keep_target = land.point((44,12))
    finale = land.point(land.finale)
    chest = min(
        (p for p in connected if p != finale and KEEP[0] <= p[1]-land.y <= KEEP[1]),
        key=lambda p: (_distance(p, keep_target), p),
    )
    taken, anchors = {start, chest, finale}, []
    for i, (x, y, zone) in enumerate(ANCHORS):
        salt = sha256(f"Dream combat v1|{land.seed}|{i}".encode()).digest()
        target = land.point((x + salt[0] % 3 - 1, y + salt[1] % 3 - 1))
        p = min(
            (p for p in connected if p not in taken and _distance(p,start)>3
             and zone[0] <= p[1]-land.y <= zone[1]),
            key=lambda p: (_distance(p,target), p),
        )
        taken.add(p)
        anchors.append((i + 1, p, zone))
    return ArenaMap(walkable,land.y,tuple(anchors),chest)

class CombatEncounter(CombatArena):
    """An authenticated player's existing Dream encounter."""

    def __init__(self, land, killed: int = 0, claimed: bool = False, *, defeated: int | None = None,
                 engine: bool = False):
        super().__init__(_layout(land),killed,claimed,defeated=defeated,engine=engine)

    def snapshot(self, x: int, y: int) -> dict:
        state = super().snapshot(x,y)
        if self.claimed:
            state["message"] = "Získal jsi Věžní relikvii."
        return state
