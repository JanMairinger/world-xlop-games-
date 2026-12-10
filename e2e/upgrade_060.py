"""Preserve an isolated synthetic 0.5.0 world, including a snow DNA fixture."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sys
from uuid import UUID

from websockets.sync.client import connect

from test_genesis import gateway_route
from test_isolation import safe_origin
from test_life import CHRONICLE
from test_multiplayer import WS_URL, send, wait_message
from test_profiles_ai import BASE, peer
from upgrade_031 import check as preserved_identity
from upgrade_050 import NAME, capture, login, normalized, walk

FIXTURE_SEED = "upgrade-060-synthetic"
FIXTURE_NAME = "Lumiflora"
SNOW_DNA = {"version": 2, "biome": "snow", "landmark": "peak", "motif": FIXTURE_NAME,
            "water": 45, "humidity": 61, "elevation": 32, "roughness": 39,
            "temperature": 11, "vegetation": 27}


def fixture(path, write_sql=False):
    """Derive a legal synthetic coordinate and implant no real user data."""
    from world.evolution import Evolution

    saved = json.loads(path.read_text())
    world = str(UUID(saved["profile"]["worldId"]))
    actor = str(UUID(saved["profile"]["id"]))
    engine = Evolution(hashlib.sha256(f"{world}:{FIXTURE_SEED}".encode()).hexdigest())
    # Plant all seven preexisting territories. Only this featured snow region
    # claims synthetic Ollama provenance; nothing calls a model during upgrade.
    snow = engine.region_at(73, 59)
    for region in engine.regions:
        engine.commit(region, SNOW_DNA if region == snow else engine.fallback(region))
    assert snow is not None
    x, y = (73, 59) if engine.passable(73, 59) else snow.center
    assert engine.passable(x, y)
    if write_sql:
        print("BEGIN;")
        print(f"""DO $$ BEGIN
          IF (SELECT count(*) FROM xlop_genesis_config) <> 1 OR NOT EXISTS
              (SELECT 1 FROM xlop_genesis_config WHERE world_id='{world}' AND seed='{FIXTURE_SEED}')
              OR NOT EXISTS (SELECT 1 FROM xlop_profile WHERE id='{actor}' AND world_id='{world}')
          THEN RAISE EXCEPTION 'Wrong isolated upgrade fixture'; END IF;
        END $$;""")
        for region in engine.regions:
            is_snow = region == snow
            dna = json.dumps(engine.dna(region), ensure_ascii=True).replace("'", "''")
            source = "ollama" if is_snow else "deterministic"
            labels = f"now(),'{FIXTURE_NAME}'" if is_snow else "NULL,NULL"
            print(f"""INSERT INTO xlop_evolution_region
              (world_id,region_id,version,dna,source,discovered_at,name)
              VALUES ('{world}','{region.id}',2,'{dna}'::jsonb,'{source}',{labels});""")
        print(f"""INSERT INTO xlop_evolution_visit (world_id,region_id,profile_id)
          VALUES ('{world}','{snow.id}','{actor}');
          INSERT INTO xlop_evolution_event (world_id,region_id,kind,label) VALUES
          ('{world}','{snow.id}','discovery',NULL), ('{world}','{snow.id}','name','{FIXTURE_NAME}');
          UPDATE xlop_profile SET x={x},y={y} WHERE world_id='{world}' AND id='{actor}';
          COMMIT;""")
    return engine, snow, (x, y)


def tiles_hash(chunks):
    return hashlib.sha256(json.dumps(chunks, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@contextmanager
def joined(owner, saved, infinite):
    with connect(WS_URL, origin=BASE, proxy=None,
                 additional_headers={"Cookie": owner.cookie_header()}, open_timeout=5) as ws:
        fields = {"genesis": True, "evolution": True}
        if infinite:
            fields["infinite"] = True
        send(ws, type="join", **fields)
        packet = wait_message(ws, "welcome")
        assert packet["selfId"] == saved["profile"]["id"]
        assert packet["worldId"] == saved["profile"]["worldId"]
        yield ws, packet


def verify(path, infinite=False):
    # Check profile, original world ID, lease authentication, private memory
    # and pending lore through normal public API+WebSocket (read-only checks).
    preserved_identity(path, upgraded=False)
    saved = json.loads(path.read_text())
    owner = login(saved)
    chronicle = [x for x in owner.success("GET", CHRONICLE)["entries"] if x["actor_id"] == saved["actor"]]
    assert chronicle == saved["chronicle"], "The factual AI chronicle changed"
    engine, snow, position = fixture(path)
    with joined(owner, saved, infinite) as (ws, welcome):
        assert welcome["world"]["tiles"] == saved["legacy_tiles"], "Village tiles changed"
        assert welcome["world"]["genesis"] == {"width": 128, "height": 64}, "Original extents changed"
        assert bool(welcome["world"].get("infinite")) is infinite
        actor = peer(welcome, saved["profile"]["id"])
        assert (actor["x"], actor["y"]) == position, "Persisted v2 player position changed"
        packet = wait_message(ws, "overview", when=lambda p: any(r["id"] == snow.id for r in p["regions"]))
        outline = next(r for r in packet["regions"] if r["id"] == snow.id)
        assert outline["name"] == FIXTURE_NAME and outline["biome"] == "snow"
        expected = engine.chunk_at(*position).public()
        chunk = wait_message(ws, "region", when=lambda p: p["region"]["id"] == expected["id"])["region"]
        assert chunk["name"] == FIXTURE_NAME and chunk.get("dnaSource") in (None, "ollama")
        assert all(chunk[key] == expected[key] for key in expected), "Existing v2 chunk changed"
    # The registered owner's persistent position stays untouched. A guest
    # walks the historic route to check byte-identical v1 geometry and name.
    with connect(WS_URL, origin=BASE, proxy=None, open_timeout=5) as ws:
        send(ws, type="join", nickname="Historik", genesis=True)
        welcome = wait_message(ws, "welcome")
        chunks = {}
        walk(ws, welcome, gateway_route(), chunks)
        walk(ws, welcome, [("ArrowRight", x, 11) for x in range(31, 63)], chunks)
        assert {k: normalized(c) for k, c in chunks.items()} == saved["v1"], "v1 terrain/IDs changed"
        assert chunks[saved["named"]]["name"] == NAME, "v1 canonical name changed"


def raster(path):
    engine, _, _ = fixture(path)
    all_tiles = [engine.chunk_at(x, y).public() for y in range(0, 64, 8) for x in range(64, 128, 8)]
    print(tiles_hash(all_tiles))


if __name__ == "__main__":
    safe_origin(BASE)
    phase, arg = sys.argv[1:]
    path = Path(arg)
    if phase == "seed":
        capture(path)
    elif phase == "sql-fixture":
        fixture(path, write_sql=True)
    elif phase == "raster":
        raster(path)
    elif phase in {"baseline", "restored", "upgrade", "rollback"}:
        verify(path, infinite=phase == "upgrade")
    else:
        raise SystemExit("Expected seed, sql-fixture, raster, baseline, restored, upgrade or rollback.")
    if phase not in {"sql-fixture", "raster"}:
        print(f"Infinite Genesis transition: {phase} OK")
