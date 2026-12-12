"""Dream blueprint compiler v1. The model never emits canonical geometry or code."""
from collections import deque
from dataclasses import dataclass, field
from hashlib import sha256

from .dream_blueprint import split_blueprint, validate_castle
from .infinite import InfiniteChunk, PORTAL_TARGETS
from .planet import contains_rect

SIZE = 64
PORTAL = (13, 10)
EXIT = (31, 56)
DOOR = (31, 38)
SLOTS = {"west": (10, 28), "east": (53, 28), "south": (31, 48)}
BITS = {slot: 1 << i for i, slot in enumerate(SLOTS)}
WALK = frozenset(".=")
STEPS = ((1,0),(-1,0),(0,1),(0,-1))
HEIGHT_QUANTUM = .36
# Profile constants are pinned for existing worlds. Model selects a kit,
# never a coordinate, numeric height, collision mask or raster.
TERRACE = {"citadel":8, "spire":9, "bastion":7}
AUTHORED_THEME_KIT = {"forest":"bastion", "mystic":"spire", "mountain":"citadel", "snow":"citadel"}


@dataclass(frozen=True, slots=True)
class DreamChunk(InfiniteChunk):
    heights: tuple[str, ...] = field(kw_only=True)

    def public(self):
        return InfiniteChunk.public(self) | {"heights": list(self.heights)}


def compile_relief(seed, style):
    """Integer 1-Lipschitz height field; all old cardinal edges still climb."""
    salt = sha256(("Dream relief v1:" + seed).encode()).digest()
    high = TERRACE[style]
    hills = [(6+salt[0]%5,15+salt[1]%7,5+salt[2]%4),
             (53+salt[3]%5,17+salt[4]%7,5+salt[5]%4),
             (8+salt[6]%8,47+salt[7]%7,4+salt[8]%3),
             (48+salt[9]%8,46+salt[10]%8,4+salt[11]%3)]
    def at(x,y):
        edge = min(x,y,SIZE-1-x,SIZE-1-y)
        dx,dy = max(16-x,0,x-47),max(10-y,0,y-38)
        floor = high-(dx+dy+1)//2
        keep = 9-max(22-x,0,x-41)-max(12-y,0,y-21)
        rolling = max(peak-max(abs(x-a),abs(y-b)) for a,b,peak in hills)
        return min(edge,max(0,floor,rolling,keep))
    return tuple("".join(str(at(x,y)) for x in range(SIZE)) for y in range(SIZE))


@dataclass(frozen=True)
class DreamLand:
    x: int
    y: int
    seed: str
    plan: dict
    tiles: tuple[str, ...]
    finale: tuple[int, int]
    style: str
    heights: tuple[str, ...]

    @property
    def door(self):
        return self.point(DOOR)

    @property
    def exit(self):
        return self.point(EXIT)

    def point(self, at):
        return self.x + at[0], self.y + at[1]

    def inside(self, x, y):
        return self.x <= x < self.x + SIZE and self.y <= y < self.y + SIZE

    def chunk(self, engine, x, y, region):
        rows = self.tiles[y-self.y:y-self.y+8]
        elevation = self.heights[y-self.y:y-self.y+8]
        return DreamChunk(engine._digest("chunk", f"{region.path}/{x}/{y}").hex(), region.id, x, y,
                          tuple(row[x-self.x:x-self.x+8] for row in rows), self.plan["biome"], None,
                          heights=tuple(row[x-self.x:x-self.x+8] for row in elevation))


def footprint(engine, x, y):
    """Four valid, aligned signed cells; never reuse an old geography gateway."""
    if x % 32 or y % 32 or not contains_rect(x,y,SIZE,SIZE):
        return ()
    if any(x <= px < x+SIZE and y <= py < y+SIZE for px,py in PORTAL_TARGETS):
        return ()
    cells = tuple(engine.region_at(a,b) for a,b in
                  ((x,y),(x+32,y),(x,y+32),(x+32,y+32)))
    return cells if all(cells) else ()


def candidates(engine, seed):
    b = engine.bounds
    possibilities = [(x,y) for y in range(b["minY"], b["minY"]+b["height"]-32,32)
                     for x in range(b["minX"], b["minX"]+b["width"]-32,32) if footprint(engine,x,y)]
    return sorted(possibilities,key=lambda p: sha256(f"{seed}:{p[0]}:{p[1]}".encode()).digest())


def reachable(tiles, start, closed=None):
    if start == closed or tiles[start[1]][start[0]] not in WALK:
        return set()
    seen, work = {start}, deque([start])
    while work:
        x,y = work.popleft()
        for dx,dy in STEPS:
            a,b = x+dx,y+dy
            p = a,b
            if (0 <= a < SIZE and 0 <= b < SIZE and p != closed and
                    p not in seen and tiles[b][a] in WALK):
                seen.add(p)
                work.append(p)
    return seen


def compile_land(value, x, y, seed, *, castle=None):
    plan, proposed = split_blueprint(value)
    style = (validate_castle(castle) if castle is not None else proposed or
             {"style":AUTHORED_THEME_KIT[plan["biome"]]})["style"]
    spice = sha256((seed + ":" + "|".join(f"{p['slot']}:{p['kind']}" for p in plan["sites"]) +
                    ":" + ":".join(plan["order"])).encode()).digest()
    ground = [["." for _ in range(SIZE)] for _ in range(SIZE)]
    for j in range(SIZE):
        for i in range(SIZE):
            if i in (0,SIZE-1) or j in (0,SIZE-1):
                ground[j][i] = "#"
            elif not (7 <= i <= 56 and 9 <= j <= 56):
                n = (i*37 + j*71 + i*j*19 + spice[(i+j)%32]) % 31
                ground[j][i] = ("T" if plan["biome"] in {"forest","mystic"} else "#") if n < 7 else "."
    def put(i,j,code):
        ground[j][i] = code

    def room(left,top,right,bottom, gap, tile="#"):
        for i in range(left,right+1):
            put(i,top,tile); put(i,bottom,tile)
        for j in range(top,bottom+1):
            put(left,j,tile); put(right,j,tile)
        put(*gap,"=")

    # Approach roads connect the exterior and every clue without crossing
    # the courtyard lock. The author chooses each satellite's structure.
    for j in range(38,57):
        put(31,j,"=")
    for i in range(10,54):
        put(i,44,"=")
    for site in plan["sites"]:
        a,b = SLOTS[site["slot"]]
        shape = site["kind"]
        for j in range(min(b,44),max(b,44)+1):
            put(a,j,"=")
        pad = 4 if shape in {"courtyard","cave"} else 3
        # The entrance faces the connected exterior track, not a random wall.
        opening = (a,b+pad if b<44 else b-pad)
        if shape == "grove":
            room(a-pad,b-pad,a+pad,b+pad,opening,"T")
        elif shape in {"cave","chapel"}:
            room(a-pad,b-pad,a+pad,b+pad,opening)
            put(a-pad+1,b-pad+1,"#"); put(a+pad-1,b-pad+1,"#")
        else:
            for i,j in ((a-pad,b-pad),(a+pad,b-pad),(a-pad,b+pad),(a+pad,b+pad)):
                put(i,j,"#")
        put(a,b,"=")

    room(16,10,47,38,DOOR)
    for i in (16,45):
        for j in (10,36):
            for a in range(i,i+3):
                for b in range(j,j+3):
                    put(a,b,"#")
    # Internal screens and lanes vary with authored layout/order; never
    # use their shape as a security gate. The one lock is checked in Hub.
    for k,j in enumerate((22,29)):
        gap = 23 + spice[k] % 17
        for i in range(17,47):
            if abs(i-gap) > 1:
                put(i,j,"#")
            else:
                put(i,j,"=")
    finale = (24 + spice[2] % 16,18)
    put(*finale,"=")
    tiles = tuple("".join(row) for row in ground)
    before = reachable(tiles, EXIT, DOOR)
    after = reachable(tiles, EXIT)
    if not set(SLOTS.values()) <= before or finale in before or finale not in after:
        raise ValueError("Dream geometry has no fair, reversible route")
    # Asymmetric solver state: gather all three clues, then only the
    # author's complete ordering can open the sole boundary tile.
    if len(set(plan["order"])) != 3 or set(plan["order"]) != set(SLOTS):
        raise ValueError("Dream puzzle graph has no actual solution")
    return DreamLand(x,y,seed,plan,tiles,finale,style,compile_relief(seed,style))
