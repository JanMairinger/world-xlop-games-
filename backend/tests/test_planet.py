"""The finite chart refuses invalid coordinates before allocation, DB or inference."""
import asyncio
from dataclasses import replace
from math import isclose, pi
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from psycopg import errors

from test_identity import HEADERS, database, register
from world.app import create_app
from world.infinite import Infinite
from world.infinite_state import InfiniteState
from world.map_data import DEFAULT_WORLD_PATH, INFINITE_GATEWAYS, load_world
from world.planet import PlanetDNA, bounds, contains, contains_rect


def test_echo_fixed_units_and_theoretical_area_do_not_define_an_allocated_grid():
    chart = PlanetDNA("01234567-89ab-cdef-0123-456789abcdef").public()
    assert chart["equatorialCircumferenceM"] == 480_000 and chart["tileEdgeMm"] == 250
    assert chart["equatorTiles"] == 1_920_000
    assert isclose(chart["sphericalRadiusM"], 480_000 / (2 * pi), abs_tol=.01)
    assert 73_338 < chart["sphericalAreaKm2"] < 73_339
    assert isinstance(chart["theoreticalSquareTileArea"], int)
    assert chart["theoreticalSquareTileArea"] > 2**40
    assert chart["domain"] == {"minX": -128, "minY": -128, "width": 384, "height": 320}
    assert chart["wrap"] is False
    assert not {"year", "months", "satellites"}.intersection(chart)


@pytest.mark.parametrize("x,y", ((-129, 0), (0, -129), (256, 0), (0, 192),
                                 (10**100, -1), (False, 1), (1.0, 1), ("1", 1)))
def test_outside_does_not_create_descriptors_chunks_or_regions(x, y):
    engine = Infinite("echo", radius=4)
    assert not contains(x, y)
    assert engine.region_at(x, y) is None
    assert engine.chunk_at(x, y) is None
    assert engine.committed_count == engine.cached_count == len(engine._descriptors) == 0


def test_chart_edges_preserve_legacy_gate_edges_and_canonical_addresses():
    world = replace(load_world(DEFAULT_WORLD_PATH), infinite=Infinite("echo", radius=4),
                    planet=PlanetDNA("chart-unit"))
    for x, y, dx, dy, tx, ty in INFINITE_GATEWAYS:
        assert world.target(x, y, dx, dy, infinite=True) == (tx, ty)
        assert world.target(tx, ty, -dx, -dy, infinite=True) == (x, y)
    for x, y, dx, dy in ((-128, -128, -1, 0), (255, 191, 1, 0),
                         (255, 191, 0, 1), (-128, -128, 0, -1)):
        assert world.target(x, y, dx, dy, infinite=True) == (x, y)
    assert world.target(14, 14, 1 << 64, 0, infinite=True) == (14, 14)
    assert world.target(14, 14, True, 0, infinite=True) == (14, 14)

    engine = world.infinite
    a, b = engine.region_at(-128, -128), engine.region_at(255, 191)
    assert (a.x, a.y, b.x, b.y) == (-128, -128, 224, 160)
    assert contains_rect(a.x, a.y, 32, 32) and contains_rect(b.x, b.y, 32, 32)
    assert not contains_rect(225, 160, 32, 32) and not contains_rect(224, 161, 32, 32)
    assert not contains_rect(224, 160, 10**100, 1)
    assert engine.resolve(a.path) == a and engine.resolve(b.path) == b and a.id != b.id
    assert engine.resolve(a.path.replace("s-1", "s-01", 1)) is None
    assert engine.cached_count == 0


def test_invalid_region_rejected_before_provider_or_persistent_state():
    async def verify():
        provider = AsyncMock()
        engine = Infinite("echo", radius=4)
        state = InfiniteState(None, None, engine, provider)
        valid = engine.region_at(255, 191)
        for invalid in (replace(valid, x=256), replace(valid, width=64), replace(valid, path="alias")):
            with pytest.raises(ValueError):
                await state.ensure(invalid)
        assert provider.await_count == 0 and not state._pending
        assert engine.committed_count == engine.cached_count == 0

    asyncio.run(verify())


def test_read_only_api_constrained_storage_idempotence_and_startup_refusal(database):
    store, _ = database
    app = create_app(store=store, allowed_origins=frozenset({HEADERS["Origin"]}))

    async def row():
        async with await store.connect() as conn:
            return await (await conn.execute("SELECT * FROM xlop_planet_dna")).fetchall()

    async def place(player, x):
        async with await store.connect() as conn:
            await conn.execute("UPDATE xlop_profile SET x=%s,y=1 WHERE id=%s", (x, player))

    async def invalid_edit():
        with pytest.raises(errors.CheckViolation):
            async with await store.connect() as conn:
                await conn.execute("UPDATE xlop_planet_dna SET equatorial_circumference_m=480001")

    with TestClient(app) as client:
        body = client.get("/api/v1/planet").json()
        assert body["name"] == "Echo" and body["regionCap"] == 32
        assert body["operatingDomain"]["width"] == 256
        assert client.put("/api/v1/planet", json={"tileEdgeMm": 1}).status_code == 405
        assert client.post("/api/v1/planet", json={"equatorTiles": 1}).status_code == 405
        player = register(client, "echocartographer").json()["profile"]
        assert body["worldId"] == player["worldId"]
        assert app.state.hub.world.infinite.cached_count == 0
    before = asyncio.run(row())
    asyncio.run(invalid_edit())
    asyncio.run(place(player["id"], 256))
    with pytest.raises(RuntimeError, match="stored coordinates in xlop_profile"):
        with TestClient(app):
            pytest.fail("unfit state started")
    assert asyncio.run(row()) == before
    asyncio.run(place(player["id"], 14))
    with TestClient(app) as client:
        assert client.get("/api/v1/planet").json() == body
    assert asyncio.run(row()) == before
