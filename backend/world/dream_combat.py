"""Private, bounded combat simulation over the existing Dream castle raster."""
from collections import deque
from dataclasses import dataclass
from hashlib import sha256

from .dream_land import DOOR, STEPS, WALK

TOTAL = 10
PLAYER_HP = 6
ENEMY_HP = 2
SWORD_RANGE = 2
SWORD_COOLDOWN = .32
TICK_INTERVAL = .42
ATTACK_WINDUP = .84
ATTACK_COOLDOWN = 1.26
HURT_IMMUNITY = .84
CHASE_DISTANCE = 7
PATROL_DISTANCE = 2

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
Point = tuple[int, int]
FULL_MASK = (1 << TOTAL) - 1
FACING = {"up": (0,-1), "down": (0,1), "left": (-1,0), "right": (1,0)}


def inside_castle(land, x: int, y: int) -> bool:
    x, y = x-land.x, y-land.y
    return 17 <= x <= 46 and 11 <= y <= 37 and land.tiles[y][x] in WALK


def _distance(a: Point, b: Point) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def _coords(p: Point) -> dict:
    return {"x": p[0], "y": p[1]}


@dataclass(slots=True)
class Enemy:
    id: int
    home: Point
    zone: tuple[int, int]
    pos: Point
    hp: int = ENEMY_HP
    attack_at: float | None = None


class CombatEncounter:
    """One player's encounter. Caller checks identity, Dream access and gate."""

    def __init__(self, land, killed: int = 0, claimed: bool = False, *, defeated: int | None = None):
        self.land = land
        self.claimed = claimed
        prefix = (1 << min(TOTAL, max(0, killed))) - 1
        self.defeated = FULL_MASK if claimed else (prefix if defeated is None else defeated & FULL_MASK)
        self.hp = PLAYER_HP
        self.knockouts = 0
        self._next_tick = 0.
        self._next_hit = 0.
        self._protected_until = 0.
        self._steps = 0
        self.event: str | None = None
        self.serial = 0
        self._anchors, self.chest = self._layout()
        self._respawn()

    @property
    def kills(self) -> int:
        return self.defeated.bit_count()

    def _walkable(self, p: Point) -> bool:
        return inside_castle(self.land,*p)

    def _layout(self) -> tuple[tuple, Point]:
        start = self.land.point((DOOR[0], DOOR[1] - 1))
        if not self._walkable(start):
            raise ValueError("Dream combat requires an open inner gate approach")
        connected, frontier = {start}, deque([start])
        while frontier:
            x, y = frontier.popleft()
            for dx, dy in STEPS:
                p = (x + dx, y + dy)
                if p not in connected and self._walkable(p):
                    connected.add(p)
                    frontier.append(p)
        keep_target = self.land.point((44,12))
        finale = self.land.point(self.land.finale)
        chest = min(
            (p for p in connected if p != finale and KEEP[0] <= p[1]-self.land.y <= KEEP[1]),
            key=lambda p: (_distance(p, keep_target), p),
        )
        taken, anchors = {start, chest, finale}, []
        for i, (x, y, zone) in enumerate(ANCHORS):
            salt = sha256(f"Dream combat v1|{self.land.seed}|{i}".encode()).digest()
            target = self.land.point((x + salt[0] % 3 - 1, y + salt[1] % 3 - 1))
            p = min(
                (p for p in connected if p not in taken and _distance(p,start)>3
                 and zone[0] <= p[1]-self.land.y <= zone[1]),
                key=lambda p: (_distance(p,target), p),
            )
            taken.add(p)
            anchors.append((i + 1, p, zone))
        return tuple(anchors), chest

    def _respawn(self):
        # Durable progress counts completed fights, not a mutable checkpoint of
        # floating timers and positions. On re-entry begin at the proper tier.
        self.enemies = [Enemy(i, p, z, p) for i, p, z in self._anchors if not self.defeated & (1 << (i-1))]

    def _note(self, event: str):
        self.event = event
        self.serial += 1

    def _in_range(self, a: Point, b: Point, maximum: int) -> bool:
        distance = _distance(a, b)
        if distance > maximum or (a[0] != b[0] and a[1] != b[1]):
            return False
        sx, sy = (b[0] > a[0]) - (b[0] < a[0]), (b[1] > a[1]) - (b[1] < a[1])
        return all(self._walkable((a[0]+i*sx,a[1]+i*sy)) for i in range(1,distance))

    def strike(self, x: int, y: int, now: float, facing: str | None = None) -> str:
        player = (x, y)
        if not self.enemies or not self._walkable(player) or (facing is not None and facing not in FACING):
            return "unavailable"
        if now < self._next_hit:
            return "cooldown"
        self._next_hit = now + SWORD_COOLDOWN
        def aim(enemy: Enemy):
            pos = enemy.pos
            if facing is None or pos == player:
                return True
            dx,dy = FACING[facing]
            return (pos[0]-x)*dx + (pos[1]-y)*dy > 0
        victims = [enemy for enemy in self.enemies if aim(enemy) and self._in_range(player,enemy.pos,SWORD_RANGE)]
        if not victims:
            self._note("miss")
            return "miss"
        enemy = min(victims, key=lambda e: (_distance(player,e.pos),e.hp,e.id))
        enemy.hp -= 1
        if enemy.hp:
            # Successful hits briefly interrupt a zombie's windup.
            enemy.attack_at = now + ATTACK_WINDUP
            self._note("hit")
            return "hit"
        self.enemies.remove(enemy)
        self.defeated |= 1 << (enemy.id-1)
        self._note("kill")
        return "kill"

    def _move(self, enemy: Enemy, player: Point, occupied: set[Point]) -> bool:
        x, y = enemy.pos
        nearby = _distance(enemy.pos,player) <= CHASE_DISTANCE
        options = [(x+dx,y+dy) for dx,dy in STEPS]
        def legal(p):
            return (p != player and p not in occupied and self._walkable(p) and
                    enemy.zone[0] <= p[1]-self.land.y <= enemy.zone[1])
        if nearby:
            candidates = [p for p in options if legal(p) and _distance(p,player)<_distance(enemy.pos,player)]
            if not candidates:
                return False
            pick = min(candidates, key=lambda p: (_distance(p,player),p))
        else:
            if (self._steps+enemy.id) % 4:
                return False
            parity = (self._steps//4+enemy.id) % 4
            options = options[parity:] + options[:parity]
            pick = next((p for p in options if legal(p) and
                         _distance(p,enemy.home) <= PATROL_DISTANCE),None)
            if pick is None:
                return False
        occupied.remove(enemy.pos)
        enemy.pos = pick
        occupied.add(pick)
        return True

    def tick(self, x: int, y: int, now: float) -> bool:
        player = (x, y)
        if not self.enemies or now < self._next_tick:
            return False
        if not self._walkable(player):
            for enemy in self.enemies:
                enemy.attack_at = None
            return False
        self._next_tick = now + TICK_INTERVAL
        self._steps += 1
        changed = False
        occupied = {enemy.pos for enemy in self.enemies}
        for enemy in self.enemies:
            if self._in_range(enemy.pos,player,1):
                if enemy.attack_at is None:
                    enemy.attack_at = now + ATTACK_WINDUP
                elif now >= enemy.attack_at and now >= self._protected_until:
                    enemy.attack_at = now + ATTACK_COOLDOWN
                    self._protected_until = now + HURT_IMMUNITY
                    self.hp -= 1
                    changed = True
                    if self.hp == 0:
                        self.hp = PLAYER_HP
                        self.knockouts += 1
                        self._next_hit = 0.
                        self._respawn()
                        self._note("ko")
                        break
                    self._note("hurt")
            else:
                enemy.attack_at = None
                changed = self._move(enemy,player,occupied) or changed
        return changed

    def claim(self, x: int, y: int) -> bool:
        player = (x, y)
        if (self.claimed or self.kills != TOTAL or not self._walkable(player) or
                not self._in_range(player,self.chest,1)):
            return False
        self.claimed = True
        self._note("claim")
        return True

    def snapshot(self, x: int, y: int) -> dict:
        return {
            "type": "dream_combat",
            "phase": "claimed" if self.claimed else "treasure" if self.kills == TOTAL else "fight",
            "hp": self.hp, "kills": self.kills, "total": TOTAL,
            "chest": _coords(self.chest),
            "enemies": [{"id": e.id, **_coords(e.pos), "hp": e.hp} for e in self.enemies],
            "event": self.event, "seq": self.serial,
            **({"message": "Získal jsi Věžní relikvii."} if self.claimed else {}),
        }
