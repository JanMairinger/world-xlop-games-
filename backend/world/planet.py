"""Echo's immutable physical scale and phase A playable chart.

Coordinates in this chart are the existing signed tile addresses. They are
not latitude/longitude. No wrapping, allocation, or model call occurs here.
"""
from dataclasses import dataclass
from math import pi

VERSION = 1
NAME = "Echo"
CIRCUMFERENCE_M = 480_000
TILE_MM = 250
EQUATOR_TILES = CIRCUMFERENCE_M * 1000 // TILE_MM
TOPOLOGY = "bounded-local-v1"
PROVENANCE = "owner-approved-issue-32"
ADOPTED_ON = "2026-12-11"
MIN_X, MIN_Y, END_X, END_Y = -128, -128, 256, 192


def contains(x, y):
    return type(x) is int and type(y) is int and MIN_X <= x < END_X and MIN_Y <= y < END_Y


def contains_rect(x, y, width, height):
    return (contains(x, y) and type(width) is int and type(height) is int
            and 0 < width <= END_X - x and 0 < height <= END_Y - y)


def bounds():
    return {"minX": MIN_X, "minY": MIN_Y, "width": END_X - MIN_X, "height": END_Y - MIN_Y}


@dataclass(frozen=True, slots=True)
class PlanetDNA:
    world_id: str

    def public(self):
        radius_m = CIRCUMFERENCE_M / (2 * pi)
        area_m2 = CIRCUMFERENCE_M ** 2 / pi
        return {
            "version": VERSION, "worldId": self.world_id, "name": NAME,
            "equatorialCircumferenceM": CIRCUMFERENCE_M, "tileEdgeMm": TILE_MM,
            "equatorTiles": EQUATOR_TILES, "sphericalRadiusM": round(radius_m, 2),
            "sphericalDiameterM": round(radius_m * 2, 2),
            "sphericalAreaKm2": round(area_m2 / 1_000_000, 2),
            "theoreticalSquareTileArea": round(area_m2 / (TILE_MM / 1000) ** 2),
            "topology": TOPOLOGY, "domain": bounds(), "wrap": False,
            "provenance": PROVENANCE, "adoptedOn": ADOPTED_ON,
        }


async def _check_rows(conn, table, world, chart, *, nullable=False):
    """Fixed internal identifiers only. Probe for one failure; never collect coordinates."""
    from psycopg import sql

    predicate = sql.SQL("(x >= %s AND x < %s AND y >= %s AND y < %s) IS NOT TRUE")
    if nullable:
        predicate += sql.SQL(" AND (x IS NOT NULL OR y IS NOT NULL)")
    where = (chart["minX"], chart["minX"] + chart["width"],
             chart["minY"], chart["minY"] + chart["height"])
    bad = await (await conn.execute(sql.SQL("SELECT 1 FROM {} WHERE world_id=%s AND {} LIMIT 1").format(
        sql.Identifier(table), predicate), (world, *where))).fetchone()
    if bad:
        raise RuntimeError(f"Planet Genesis: stored coordinates in {table} do not fit Echo; no rows changed")


async def initialize_planet(store, world_id, map_id, operating_bounds):
    """Add one world-scoped record. Refuse incompatible persisted coordinates."""
    async with await store.connect() as conn:
        await conn.execute("SELECT pg_advisory_xact_lock(8104, 9)")
        await _check_rows(conn, "xlop_guest", map_id, bounds())
        for table in ("xlop_profile", "xlop_life_state"):
            await _check_rows(conn, table, world_id, bounds(), nullable=True)
        for table in ("xlop_civ_object", "xlop_civ_construction"):
            await _check_rows(conn, table, world_id, bounds())
        await _check_rows(conn, "xlop_infinite_position", world_id, operating_bounds)
        orphan = await (await conn.execute("""
            SELECT 1 FROM xlop_infinite_position p
             WHERE p.world_id=%s AND NOT EXISTS (
                 SELECT 1 FROM xlop_infinite_region r
                  WHERE r.world_id=p.world_id AND p.x>=r.x AND p.x<r.x+32
                    AND p.y>=r.y AND p.y<r.y+32
             ) LIMIT 1
        """, (world_id,))).fetchone()
        if orphan:
            raise RuntimeError("Planet Genesis: stored signed position has no committed region; no rows changed")
        # InfiniteState already verified the full canonical region identities,
        # shapes, immutable seed and operating radius before reaching here.
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS xlop_planet_dna (
                world_id uuid PRIMARY KEY REFERENCES xlop_instance_identity(namespace_id),
                version integer NOT NULL CHECK (version = 1),
                name text NOT NULL CHECK (name = 'Echo'),
                equatorial_circumference_m integer NOT NULL CHECK (equatorial_circumference_m = 480000),
                tile_edge_mm integer NOT NULL CHECK (tile_edge_mm = 250),
                coordinate_schema text NOT NULL CHECK (coordinate_schema = 'bounded-local-v1'),
                provenance text NOT NULL CHECK (provenance = 'owner-approved-issue-32'),
                adopted_on date NOT NULL CHECK (adopted_on = DATE '2026-12-11'),
                created_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        canonical = (VERSION, NAME, CIRCUMFERENCE_M, TILE_MM, TOPOLOGY, PROVENANCE, ADOPTED_ON)
        await conn.execute("""
            INSERT INTO xlop_planet_dna
                (world_id, version, name, equatorial_circumference_m, tile_edge_mm, coordinate_schema,
                 provenance, adopted_on)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (world_id) DO NOTHING
        """, (world_id, *canonical))
        saved = await (await conn.execute("""
            SELECT version,name,equatorial_circumference_m,tile_edge_mm,coordinate_schema,provenance,
                   to_char(adopted_on,'YYYY-MM-DD')
              FROM xlop_planet_dna WHERE world_id=%s
        """, (world_id,))).fetchone()
        if saved != canonical:
            raise RuntimeError("Planet Genesis: stored DNA does not match the fixed Echo contract")
    return PlanetDNA(str(world_id))
