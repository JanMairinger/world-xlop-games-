"""Reusable, server-authoritative game combat; no I/O, clock, AI or map imports."""
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

STEPS = ((1,0),(-1,0),(0,1),(0,-1))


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

# Fictional game balance, in tiles and seconds. No physical weapon model.
WEAPONS = {"sword": (2, .32), "auto": (8, .34), "photon": (12, .68)}
MAGAZINE, RESERVE = 12, 72
Point = tuple[int, int]
FULL_MASK = (1 << TOTAL) - 1
FACING = {"up": (0,-1), "down": (0,1), "left": (-1,0), "right": (1,0)}


@dataclass(frozen=True, slots=True)
class ArenaMap:
    walkable: Callable[[Point], bool]
    zone_origin: int
    anchors: tuple[tuple[int, Point, tuple[int, int]], ...]
    chest: Point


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
    pose: str = "idle"
    flinch_until: float = 0.
    guard_until: float = 0.


class CombatArena:
    """One private encounter; a map adapter supplies trusted terrain and spawns."""

    def __init__(self, arena: ArenaMap, killed: int = 0, claimed: bool = False, *,
                 defeated: int | None = None, engine: bool = False):
        self._arena = arena
        self.engine = engine
        self.total = len(arena.anchors)
        if not 1 <= self.total <= TOTAL or {e[0] for e in arena.anchors} != set(range(1,self.total+1)):
            raise ValueError("Arena must define 1–10 consecutive enemy IDs")
        self.full_mask = (1 << self.total)-1
        self.weapon = "sword"
        self.ammo = MAGAZINE
        self.reserve = RESERVE
        self.reload_at = 0.
        self.guard_until = 0.
        self.guard_ready = 0.
        self.trail: list[dict] = []
        self.claimed = claimed
        prefix = (1 << min(self.total, max(0, killed))) - 1
        self.defeated = self.full_mask if claimed else (prefix if defeated is None else defeated & self.full_mask)
        self.hp = PLAYER_HP
        self.knockouts = 0
        self._next_tick = 0.
        self._next_hit = 0.
        self._protected_until = 0.
        self._steps = 0
        self.event: str | None = None
        self.serial = 0
        self._anchors, self.chest = arena.anchors, arena.chest
        self._respawn()

    @property
    def kills(self) -> int:
        return self.defeated.bit_count()

    def _walkable(self, p: Point) -> bool:
        return self._arena.walkable(p)

    def _respawn(self):
        # Durable progress counts completed fights, not a mutable checkpoint of
        # floating timers and positions. On re-entry begin at the proper tier.
        self.enemies = [Enemy(i, p, z, p) for i, p, z in self._anchors if not self.defeated & (1 << (i-1))]

    def _note(self, event: str):
        self.event = event
        self.trail = []
        self.serial += 1

    def _in_range(self, a: Point, b: Point, maximum: int) -> bool:
        distance = _distance(a, b)
        if distance > maximum or (a[0] != b[0] and a[1] != b[1]):
            return False
        sx, sy = (b[0] > a[0]) - (b[0] < a[0]), (b[1] > a[1]) - (b[1] < a[1])
        return all(self._walkable((a[0]+i*sx,a[1]+i*sy)) for i in range(1,distance))

    def arm(self, weapon: str) -> bool:
        if not self.engine or not self.enemies or weapon not in WEAPONS or weapon == self.weapon:
            return False
        self.weapon = weapon
        self.guard_until = self.reload_at = 0.
        self._note("equip")
        return True

    def reload(self, now: float) -> bool:
        if (not self.engine or not self.enemies or self.weapon != "auto" or self.reload_at or
                self.ammo == MAGAZINE or not self.reserve):
            return False
        self.reload_at = now + .95
        self._note("reload")
        return True

    def guard(self, now: float) -> bool:
        if not self.engine or not self.enemies or self.weapon != "sword" or now < self.guard_ready:
            return False
        self.guard_until, self.guard_ready = now + .86, now + 1.48
        self._note("guard")
        return True

    def strike(self, x: int, y: int, now: float, facing: str | None = None) -> str:
        player = (x, y)
        if not self.enemies or not self._walkable(player) or (facing is not None and facing not in FACING):
            return "unavailable"
        if now < self._next_hit or self.reload_at or now < self.guard_until:
            return "cooldown"
        weapon = self.weapon if self.engine else "sword"
        maximum, delay = WEAPONS[weapon]
        if weapon != "sword" and facing is None:
            return "unavailable"
        self._next_hit = now + delay
        trace = []
        if weapon == "auto":
            if not self.ammo:
                self._note("empty")
                return "empty"
            self.ammo -= 1
        if weapon != "sword":
            dx, dy = FACING[facing]
            for i in range(1, maximum+1):
                cell = (x+i*dx,y+i*dy)
                if not self._walkable(cell):
                    break
                trace.append(cell)
                if any(m.pos == cell for m in self.enemies):
                    break
            victims = [enemy for enemy in self.enemies if enemy.pos in trace or enemy.pos == player]
        else:
            victims = [enemy for enemy in self.enemies if self._in_range(player,enemy.pos,SWORD_RANGE)
                       and (facing is None or enemy.pos == player or
                            (enemy.pos[0]-x)*FACING[facing][0] + (enemy.pos[1]-y)*FACING[facing][1] > 0)]
        result = "miss"
        if victims:
            enemy = min(victims, key=lambda e: (_distance(player,e.pos),e.hp,e.id))
            if self.engine and weapon == "sword" and enemy.pose == "guard" and now < enemy.guard_until:
                enemy.guard_until = now
                enemy.pose = "windup"
                enemy.attack_at = now + ATTACK_WINDUP
                result = "blocked"
            else:
                enemy.hp -= 1
                if enemy.hp:
                    enemy.attack_at = now + ATTACK_WINDUP
                    enemy.flinch_until = now + .29
                    enemy.pose = "hit"
                    result = "hit"
                else:
                    self.enemies.remove(enemy)
                    self.defeated |= 1 << (enemy.id-1)
                    result = "kill"
        if not self.enemies:
            self.reload_at = self.guard_until = 0.
        self._note(result)
        if weapon == "photon":
            self.trail = [_coords(p) for p in trace]
        return result

    def _move(self, enemy: Enemy, player: Point, occupied: set[Point]) -> bool:
        x, y = enemy.pos
        nearby = _distance(enemy.pos,player) <= CHASE_DISTANCE
        options = [(x+dx,y+dy) for dx,dy in STEPS]
        def legal(p):
            return (p != player and p not in occupied and self._walkable(p) and
                    enemy.zone[0] <= p[1]-self._arena.zone_origin <= enemy.zone[1])
        if nearby:
            candidates = [p for p in options if legal(p) and _distance(p,player)<_distance(enemy.pos,player)]
            if candidates:
                pick = min(candidates, key=lambda p: (_distance(p,player),p))
            elif self.engine:
                # A guard can round a pillar, but keeps its assigned castle
                # zone. Cap work and check the route only on selected ticks.
                pick = None
                if (self._steps+enemy.id) % 3 == 0:
                    queue = deque((q,q) for q in options if legal(q))
                    seen = {enemy.pos, *(q for q,_ in queue)}
                    while queue and len(seen) < 56:
                        node, first = queue.popleft()
                        if _distance(node,player)==1:
                            pick = first
                            break
                        for dx,dy in STEPS:
                            nxt = (node[0]+dx,node[1]+dy)
                            if nxt not in seen and legal(nxt):
                                queue.append((nxt,first)); seen.add(nxt)
                if pick is None:
                    return False
            else:
                return False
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
        if self.engine:
            if self.reload_at and now >= self.reload_at:
                rounds = min(MAGAZINE - self.ammo, self.reserve)
                self.ammo += rounds
                self.reserve -= rounds
                self.reload_at = 0.
                self._note("loaded")
                changed = True
            else:
                changed = False
            if self.guard_until and now >= self.guard_until:
                self.guard_until = 0.
                changed = True
        else:
            changed = False
        self._next_tick = now + TICK_INTERVAL
        self._steps += 1
        occupied = {enemy.pos for enemy in self.enemies}
        for enemy in self.enemies:
            old_pose = enemy.pose
            if self.engine and now < enemy.flinch_until:
                continue
            if self._in_range(enemy.pos,player,1):
                if enemy.attack_at is None:
                    enemy.attack_at = now + ATTACK_WINDUP
                    enemy.pose = "windup"
                    if self.engine and (self._steps + enemy.id) % 3 == 0:
                        enemy.guard_until = now + .55
                        enemy.pose = "guard"
                elif self.engine and old_pose in ("hit","attack","guard") and now >= enemy.guard_until:
                    enemy.pose = "windup"
                if now >= enemy.attack_at and now >= self._protected_until:
                    enemy.attack_at = now + ATTACK_COOLDOWN
                    self._protected_until = now + HURT_IMMUNITY
                    enemy.pose = "attack"
                    if self.engine and now < self.guard_until:
                        self.guard_until = 0.
                        self._note("parry")
                        changed = True
                        continue
                    self.hp -= 1
                    changed = True
                    if self.hp == 0:
                        self.hp = PLAYER_HP
                        self.knockouts += 1
                        self._next_hit = 0.
                        if self.engine:
                            self.ammo, self.reserve = MAGAZINE, RESERVE
                            self.reload_at = self.guard_until = 0.
                        self._respawn()
                        self._note("ko")
                        break
                    self._note("hurt")
            else:
                enemy.attack_at = None
                moved = self._move(enemy,player,occupied)
                enemy.pose = "walk" if moved or self.engine and _distance(enemy.pos,player)<=CHASE_DISTANCE else "idle"
                changed = moved or changed
            changed = changed or (self.engine and enemy.pose != old_pose)
        return changed

    def claim(self, x: int, y: int) -> bool:
        player = (x, y)
        if (self.claimed or self.kills != self.total or not self._walkable(player) or
                not self._in_range(player,self.chest,1)):
            return False
        self.claimed = True
        self._note("claim")
        return True

    def snapshot(self, x: int, y: int) -> dict:
        return {
            "type": "dream_combat",
            "phase": "claimed" if self.claimed else "treasure" if self.kills == self.total else "fight",
            "hp": self.hp, "kills": self.kills, "total": self.total,
            "chest": _coords(self.chest),
            "enemies": [{"id": e.id, **_coords(e.pos), "hp": e.hp, **({"pose": e.pose} if self.engine else {})} for e in self.enemies],
            "event": self.event, "seq": self.serial,
            **({"loadout": {"weapon": self.weapon, "ammo": self.ammo, "reserve": self.reserve,
                            "reloading": bool(self.reload_at), "guarding": bool(self.guard_until)},
                "trail": self.trail} if self.engine else {}),
        }
