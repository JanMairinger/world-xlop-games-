"""Independent, reduced globe proofs; never enumerate Echo's real-sized surface."""
from collections import Counter
import math
import uuid

import pytest

from world.infinite import Infinite
from world.map_data import INFINITE_GATEWAYS
from world.planet import CIRCUMFERENCE_M, EQUATOR_TILES, contains
from world.planet_topology import (
    CHUNK, ECHO, REGION, RADIUS_M, SEAMS, SIDE, CubeSphere, Direction, Face,
    GlobalAddress, LegacyPatch, LegacyPoint, Step, Tile,
)

WORLD = uuid.UUID("213fb84e-f282-4bc4-a105-32af1cbe6ecc")


def on_side(face, side, i, edge):
    return Tile(face, edge - 1 if side is Direction.E else 0, i) if side in (Direction.E, Direction.W) else (
        Tile(face, i, edge - 1 if side is Direction.N else 0)
    )


def side_vertices(g, face, side, i):
    n = g.edge
    points = {"E": ((n, i), (n, i + 1)), "W": ((0, i), (0, i + 1)),
              "N": ((i, n), (i + 1, n)), "S": ((i, 0), (i + 1, 0))}[side.name]
    return frozenset(g.vertex(face, *p) for p in points)


@pytest.mark.parametrize("edge", [1, 2, 7, 32])
def test_every_seam_is_reversible_and_meets_geometrically(edge):
    g = CubeSphere(edge)
    assert len(SEAMS) == 24 and sum(s.reverse_index for s in SEAMS.values()) > 0
    undirected = {frozenset((f, s.face)) for (f, _), s in SEAMS.items()}
    assert len(undirected) == 12
    for (f, d), seam in SEAMS.items():
        seen = set()
        for i in range(edge):
            src = on_side(f, d, i, edge)
            step = g.move(src, d)
            assert step.tile.face == seam.face and step.heading is seam.entering_side.opposite
            assert g.move(step.tile, step.heading.opposite) == Step(src, d.opposite)
            j = step.tile.v if seam.entering_side in (Direction.E, Direction.W) else step.tile.u
            assert side_vertices(g, f, d, i) == side_vertices(g, seam.face, seam.entering_side, j)
            seen.add(step.tile)
        assert len(seen) == edge


def test_reduced_globe_is_one_closed_sphere_not_a_torus():
    g = CubeSphere(8)
    vertices, borders, visited = set(), Counter(), set()
    edges = 0
    for face in Face:
        for u in range(g.edge):
            for v in range(g.edge):
                corners = [g.vertex(face, x, y) for x, y in ((u, v), (u+1, v), (u+1, v+1), (u, v+1))]
                vertices.update(corners)
                for a, b in zip(corners, corners[1:] + corners[:1]):
                    borders[frozenset((a, b))] += 1
                edges += 1
    assert set(borders.values()) == {2}
    assert len(vertices) - len(borders) + edges == 2  # Sphere's Euler characteristic
    pending = [Tile(Face.PX, 0, 0)]
    while pending:
        t = pending.pop()
        if t in visited:
            continue
        visited.add(t)
        next_ = {g.move(t, d).tile for d in Direction}
        assert len(next_) == 4 and t not in next_
        pending.extend(next_ - visited)
    assert len(visited) == g.cell_count
    assert g.vertex(Face.PZ, 4, 4) == (0., 0., 1.)
    assert g.vertex(Face.NZ, 4, 4) == (0., 0., -1.)


def test_one_exact_equatorial_loop_without_duplicate_cells_on_micro_globe():
    g = CubeSphere(8)
    start = current = Tile(Face.PX, 0, 4)
    seen = set()
    faces = []
    for _ in range(g.equator_intervals):
        assert current not in seen
        seen.add(current)
        if not faces or faces[-1] is not current.face:
            faces.append(current.face)
        step = g.move(current, Direction.E)
        assert step.heading is Direction.E
        current = step.tile
    assert current == start
    assert faces == [Face.PX, Face.PY, Face.NX, Face.NY]
    assert len(seen) == 32
    assert ECHO.equator_intervals == EQUATOR_TILES == 1_920_000
    assert ECHO.cell_count == 1_382_400_000_000 and SIDE == 480_000
    assert math.isclose(2 * math.pi * RADIUS_M / ECHO.equator_intervals, .25, abs_tol=1e-14)
    start_vertex, end_vertex = (ECHO.vertex(Face.PX, SIDE // 2 + i, SIDE // 2) for i in (0, 1))
    separation = math.atan2(end_vertex[1], end_vertex[0]) - math.atan2(start_vertex[1], start_vertex[0])
    assert math.isclose(separation * RADIUS_M, .25, rel_tol=1e-9)
    assert round(RADIUS_M * 2 * math.pi) == CIRCUMFERENCE_M


def test_total_surface_area_and_non_uniform_local_metric():
    g = CubeSphere(8)
    area = math.fsum(g.tile_metrics(Tile(face, u, v))[1]
                     for face in Face for u in range(g.edge) for v in range(g.edge))
    assert math.isclose(area, 4 * math.pi * RADIUS_M**2, rel_tol=1e-12)
    lengths, mid = ECHO.tile_metrics(Tile(Face.PX, SIDE // 2, SIDE // 2))
    diagonal, corner = ECHO.tile_metrics(Tile(Face.PX, 0, 0))
    assert lengths == pytest.approx((.25,) * 4, rel=1e-8)
    assert mid == pytest.approx(.25**2, rel=1e-8)
    assert all(0.20 < edge < 0.26 for edge in diagonal)
    assert 0.035 < corner < .055 < mid


@pytest.mark.parametrize("label", [
    "cube-v1/px/-1/0", "cube-v1/px/00/0", "cube-v1/px/0/+1", "cube-v1/PX/0/0",
    "cube-v2/px/0/0", "cube-v1/px/480000/0", "cube-v1/pz/0/99999999",
    "cube-v1/px/０/0", "cube-v1/nz/4/2\n", "cube-v1/no/0/0", "x" * 10000, None, {},
])
def test_canonical_addresses_reject_bad_inputs(label):
    with pytest.raises(ValueError):
        ECHO.parse(label)


def test_strict_move_rejects_bad_types_and_does_not_wrap_aliases():
    for tile in (Tile(Face.PX, True, 0), Tile(Face.NX, 0., 0), Tile("nx", 0, 0),
                 Tile(Face.NZ, 10**100, 0), Tile(Face.PX, -1, 0)):
        with pytest.raises(ValueError):
            ECHO.move(tile, Direction.N)
    with pytest.raises(ValueError):
        ECHO.move(Tile(Face.PX, 1, 1), (1, 1))
    with pytest.raises(ValueError):
        CubeSphere(SIDE + 1)
    with pytest.raises(ValueError):
        CubeSphere(True)
    with pytest.raises(ValueError):
        LegacyPatch(CubeSphere(256))
    t = Tile(Face.NZ, SIDE-1, SIDE-1)
    assert ECHO.parse(ECHO.label(t)) == t


def test_legacy_patch_round_trips_without_rehashing_old_regions_gates_or_tiles():
    p = LegacyPatch()
    g = Infinite("isolated-echo", radius=4)
    for x, y, dx, dy, tx, ty in INFINITE_GATEWAYS:
        old, next_ = p.to_cube(x, y), p.to_cube(tx, ty)
        assert p.to_legacy(old) == LegacyPoint(x, y) and p.resolve(WORLD, next_) == LegacyPoint(tx, ty)
        assert (next_.u > old.u) - (next_.u < old.u) == dx
        assert (old.v > next_.v) - (old.v < next_.v) == dy
    for x, y in ((-128, -128), (255, 191), (14, 14), (73, 59), (14, -1), (-1, 11)):
        assert p.resolve(WORLD, p.to_cube(x, y)) == LegacyPoint(x, y)
    old = g.region_at(14, -1)
    g.commit(old, g.fallback(old))
    before = g.chunk_at(14, -1).public()
    mapped = p.resolve(WORLD, p.to_cube(14, -1))
    assert g.chunk_at(mapped.x, mapped.y).public() == before
    for x, y in ((-129, 0), (256, 0), (0, -129), (0, 192)):
        with pytest.raises(ValueError):
            p.to_cube(x, y)


def test_global_address_is_deterministic_namespaced_sparse_and_disjoint():
    p = LegacyPatch()
    old = p.to_cube(255, 0)
    new = ECHO.move(old, Direction.E).tile
    first = p.resolve(WORLD, new)
    assert isinstance(first, GlobalAddress)
    assert first.region_origin.u % REGION == 0 and first.chunk_origin.u % CHUNK == 0
    for dv in (0, REGION - 1):
        for du in (0, REGION - 1):
            t = Tile(Face.PX, first.region_origin.u + du, first.region_origin.v + dv)
            assert p.to_legacy(t) is None
            assert p.resolve(WORLD, t).region_id == first.region_id
    assert LegacyPatch().resolve(WORLD, ECHO.parse(ECHO.label(new))) == first
    other = p.resolve(uuid.UUID(int=WORLD.int+1), new)
    assert other.region_id != first.region_id and other.geology_seed != first.geology_seed
    with pytest.raises(ValueError):
        p.resolve(str(WORLD), new)
    assert contains(255, 0)  # Existing authority is used right up to its last column.
