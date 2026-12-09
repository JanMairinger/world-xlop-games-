"""Bounded deterministic navigation over the server's canonical tile map."""

from collections import deque
from dataclasses import dataclass
from itertools import islice
import re
import unicodedata

from .map_data import WorldMap


Tile = tuple[int, int]
_CARDINAL = ((1, 0), (0, 1), (-1, 0), (0, -1))
_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}", re.ASCII)
MAX_VISITED = 4096
MAX_STEPS = 64
MAX_CHOICES = 8
_MAX_CONFIG_SITES = 32


@dataclass(frozen=True)
class Site:
    id: str
    label: str
    x: int
    y: int

    @property
    def tile(self) -> Tile:
        return self.x, self.y


REST = Site("rest", "Odpočinek", -1, -1)

_VILLAGE_SITES = (
    Site("sign", "Cedule na návsi", 13, 10),
    Site("north_path", "Severní pěšina", 15, 8),
    Site("south_path", "Jižní pěšina", 14, 17),
    Site("pond", "Břeh rybníka", 8, 15),
    Site("east_clearing", "Východní mýtina", 21, 9),
)


def public_choice(site: Site) -> dict[str, str]:
    return {"id": site.id, "label": site.label}


def _parse_site(record: object, world: WorldMap) -> Site | None:
    if not isinstance(record, dict):
        return None
    key, label, x, y = (record.get(field) for field in ("id", "label", "x", "y"))
    if not isinstance(key, str) or not _ID.fullmatch(key) or key == REST.id:
        return None
    if not isinstance(label, str) or len(label) > 64:
        return None
    label = unicodedata.normalize("NFC", label.strip())
    if not 1 <= len(label) <= 64 or not any(c.isalnum() for c in label) or any(
        c not in " -'’" and unicodedata.category(c)[0] not in "LMN" for c in label
    ):
        return None
    if type(x) is not int or type(y) is not int or not world.passable(x, y):
        return None
    return Site(key, label, x, y)


def sites_for(world: WorldMap) -> tuple[Site, ...]:
    """Only coordinates from authoritative map data ever reach the planner.

    Explicit 'sites' overrides the defaults (an empty list means no exploration).
    Names are decorative; omitted and invalid entries cannot create a route.
    """
    raw = world.data.get("sites")
    if isinstance(raw, list):
        result: list[Site] = []
        ids: set[str] = set()
        tiles: set[Tile] = set()
        for record in raw[:_MAX_CONFIG_SITES]:
            site = _parse_site(record, world)
            if site and site.id not in ids and site.tile not in tiles:
                result.append(site)
                ids.add(site.id)
                tiles.add(site.tile)
        return tuple(result)

    if world.id == "gemma-village":
        sites = tuple(site for site in _VILLAGE_SITES if world.passable(*site.tile))
        if world.genesis:
            sites += tuple(Site("g_" + region.id[:24], f"Východní kraj {index}", *region.center)
                           for index, region in enumerate(world.genesis.regions, 1))
        if world.evolution:
            labels = {"forest": "Les", "meadow": "Louka", "mountain": "Hory", "wetland": "Mokřady",
                      "desert": "Poušť", "snow": "Sněžná krajina", "mystic": "Tajemná krajina"}
            sites += tuple(Site("e_" + r.id[:24], labels[dna["biome"]] + f" {i}", *r.center)
                           for i, r in enumerate(world.evolution.regions, 1)
                           if (dna := world.evolution.dna(r)) is not None)
        return sites

    x, y = world.spawn
    sign = world.data["sign"]
    mayor = world.data["mayor"]
    candidates = (
        Site("sign", "Světová cedule", sign["x"], sign["y"]),
        Site("square", "Místo setkání", mayor["x"], mayor["y"]),
        Site("west_path", "Západní pěšina", x - 1, y),
        Site("north_path", "Severní pěšina", x, y - 1),
        Site("east_path", "Východní pěšina", x + 1, y),
        Site("south_path", "Jižní pěšina", x, y + 1),
    )
    seen: set[Tile] = set()
    result = []
    for site in candidates:
        if site.tile not in seen and world.passable(*site.tile):
            seen.add(site.tile)
            result.append(site)
    return tuple(result)


def _search(world: WorldMap, start: Tile, targets: set[Tile],
            blocked: set[Tile]) -> dict[Tile, Tile | None]:
    """One bounded BFS shared by path selection and multi-site discovery."""
    if not targets or not world.passable(*start):
        return {}
    targets = targets - {start}
    parents: dict[Tile, Tile | None] = {start: None}
    pending = deque([(start, 0)])
    while targets and pending and len(parents) < MAX_VISITED:
        current, depth = pending.popleft()
        if depth >= MAX_STEPS:
            continue
        x, y = current
        for dx, dy in _CARDINAL:
            tile = world.target(x, y, dx, dy)
            if tile in parents or tile in blocked or not world.passable(*tile):
                continue
            parents[tile] = current
            targets.discard(tile)
            if not targets or len(parents) >= MAX_VISITED:
                break
            pending.append((tile, depth + 1))
    return parents


def route(world: WorldMap, start: Tile, goal: Tile, occupied=()) -> tuple[Tile, ...] | None:
    """Shortest path excluding start, or None if blocked or outside bounds.

    The occupancy snapshot may include this companion's own starting tile.
    Every later tile, including the goal, must be free.
    """
    if not world.passable(*goal):
        return None
    if goal == start:
        return ()
    blocked = set(occupied)
    if goal in blocked:
        return None
    parents = _search(world, start, {goal}, blocked)
    if goal not in parents:
        return None
    result = []
    tile = goal
    while tile != start:
        result.append(tile)
        previous = parents[tile]
        assert previous is not None
        tile = previous
    return tuple(reversed(result))


def choices(world: WorldMap, start: Tile, occupied=(), recent=()) -> tuple[Site, ...]:
    """Offer REST and reachable sites; recent IDs are ordered newest first."""
    blocked = set(occupied)
    candidates = tuple(site for site in sites_for(world)
                       if site.tile != start and site.tile not in blocked)
    if world.genesis:
        # Only the next/previous area, plus the nearest spot in the direction
        # of the east gate. No planner traversal of remote inactive chunks.
        generated = [site for site in candidates if site.id.startswith("g_")]
        near = [site for site in generated if abs(site.x - start[0]) <= 16]
        if start[0] < world.width and generated:
            first = generated[0]
            near = [first] if start[0] >= 18 else []
        local = [site for site in candidates if not site.id.startswith(("g_", "e_"))]
        frontier = [site for site in candidates if site.id.startswith("e_")
                    and start[0] >= 54 and abs(site.x-start[0]) + abs(site.y-start[1]) <= 42]
        frontier.sort(key=lambda site: abs(site.x-start[0]) + abs(site.y-start[1]))
        if start[0] >= 64:
            local = []
        candidates = tuple(frontier[:3] + near + local) if start[0] >= 18 else tuple(local)
    reachable = _search(world, start, {site.tile for site in candidates}, blocked)
    valid = [site for site in candidates if site.tile in reachable]
    # The two most recent sites should not be offered again while there are
    # other destinations. On tiny maps allow the least recently visited one.
    latest = tuple(islice(recent, 2))
    preferred = [site for site in valid if site.id not in latest]
    if not preferred and valid:
        preferred = [max(valid, key=lambda site: latest.index(site.id))]
    return REST, *preferred[:MAX_CHOICES - 1]
