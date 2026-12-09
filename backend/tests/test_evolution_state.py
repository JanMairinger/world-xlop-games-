"""World DNA transport and durable region overlays in a disposable schema."""
import asyncio
from dataclasses import dataclass
import json
import os
from types import SimpleNamespace
import uuid

import pytest

from test_genesis_state import prepare, human
from test_identity import database
from world.evolution_state import EvolutionState, local_dna_provider
from world.genesis_state import GenesisState


@dataclass(frozen=True)
class Region:
    id: str
    x: int = 64
    y: int = 0
    width: int = 24
    height: int = 16


class SampleEngine:
    """Isolate storage from the generator's separate geometry/DNA tests."""
    regions = (Region("a" * 64), Region("b" * 64, x=88))

    def __init__(self):
        self.values = {}

    def prepare(self, region, text):
        if text is not None and text != {"biome": "wetland"}:
            raise ValueError("Invalid fixture DNA")
        return {"version": 2, "biome": "forest" if text is None else text["biome"]}

    def similarity(self, left, a, right, b):
        return 1.0 if a["biome"] == b["biome"] else 0.0

    def commit(self, region, dna):
        assert self.values.setdefault(region, dna.copy()) == dna

    def dna(self, region):
        value = self.values.get(region)
        return value.copy() if value is not None else None


def test_local_dna_provider_policy_and_bounded_json():
    for url in (
        "https://127.0.0.1:11434", "http://example.test:11434", "http://localhost:11434",
        "http://ollama:8000", "http://127.0.0.1:11434/api/generate", "http://127.0.0.1:11434?x=1",
        "http://user@127.0.0.1:11434", "http://127.0.0.1",
    ):
        with pytest.raises(ValueError):
            local_dna_provider(url)
    assert local_dna_provider(None) is None

    async def verify():
        request_count = 0
        mode = "valid"

        async def handler(reader, writer):
            nonlocal request_count
            try:
                request_count += 1
                headers = await reader.readuntil(b"\r\n\r\n")
                assert headers.startswith(b"POST /api/generate HTTP/1.1")
                length = next(int(line.split(b":", 1)[1]) for line in headers.splitlines()
                              if line.lower().startswith(b"content-length:"))
                request = json.loads(await reader.readexactly(length))
                assert request["format"]["additionalProperties"] is False
                assert request["stream"] is False
                if mode == "redirect":
                    writer.write(b"HTTP/1.1 302 Found\r\nLocation: /no\r\nContent-Length: 0\r\n\r\n")
                elif mode == "large":
                    writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 8193\r\n\r\n")
                else:
                    response = '{"biome":"wetland"}' if mode == "valid" else '{"biome":"forest","biome":"wetland"}'
                    body = json.dumps({"done": True, "response": response}).encode()
                    writer.write(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n" +
                                 f"{len(body):x}\r\n".encode() + body + b"\r\n0\r\n\r\n")
                await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        async with await asyncio.start_server(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            propose = local_dna_provider(f"http://127.0.0.1:{port}")
            assert await propose(SampleEngine.regions[0]) == {"biome": "wetland"}
            for invalid_response in ("redirect", "large", "duplicate"):
                mode = invalid_response
                assert await propose(SampleEngine.regions[0]) is None
            assert request_count == 4  # One per attempt, no redirect follow-up.
    asyncio.run(verify())


def test_world_dna_is_single_flight_immutable_and_lazy(database):
    store, _ = database

    async def verify():
        identity = await prepare(store)
        await GenesisState(store, identity).initialize("Aethel-34")
        count = 0
        entered = asyncio.Event()
        unblock = asyncio.Event()

        async def provider(_):
            nonlocal count
            count += 1
            entered.set()
            await unblock.wait()
            return {"biome": "wetland"}

        engine = SampleEngine()
        state = EvolutionState(store, identity, engine, provider)
        await state.initialize()
        first, second = engine.regions
        assert engine.dna(first) is None
        assert await state.discovered() == []
        started = asyncio.create_task(state.ensure(first))
        await entered.wait()
        in_parallel = [asyncio.create_task(state.ensure(first)) for _ in range(5)]
        assert (await state.ensure(second))["biome"] == "forest"  # Busy provider => stable fallback.
        unbiased = started.cancel()
        assert unbiased
        unblock.set()
        with pytest.raises(asyncio.CancelledError):
            await started
        assert all(row["biome"] == "wetland" for row in await asyncio.gather(*in_parallel))
        assert count == 1
        assert (await state.read(first)) == {"discovered": False, "biome": "wetland", "dnaSource": "ollama"}
        new = SampleEngine()
        restarted = EvolutionState(store, identity, new, provider)
        await restarted.initialize()
        assert (await restarted.ensure(first))["biome"] == "wetland"
        assert count == 1
        assert await restarted.discovered() == []
        async with await store.connect() as conn:
            assert await (await conn.execute("SELECT COUNT(*) FROM xlop_evolution_region")).fetchone() == (2,)
            assert await (await conn.execute("SELECT COUNT(*) FROM xlop_genesis_region")).fetchone() == (0,)
        await state.close()
        await restarted.close()
    asyncio.run(verify())


def test_verified_module_events_roles_scopes_and_first_name(database):
    store, _ = database

    async def verify():
        identity = await prepare(store)
        old = GenesisState(store, identity)
        await old.initialize("Lyria-55")
        other_world = str(uuid.uuid4())
        agent = str(uuid.uuid4())
        async with await store.connect() as conn:
            await conn.execute("INSERT INTO xlop_world(id,definition) VALUES('evolution-peer','{}'::jsonb)")
            await conn.execute("INSERT INTO xlop_instance_identity(map_id,namespace_id) VALUES('evolution-peer',%s)",
                               (other_world,))
            first = await human(conn, identity.world_id)
            second = await human(conn, identity.world_id)
            outsider = await human(conn, other_world)
            await conn.execute("""
                INSERT INTO xlop_companion(id,owner_id,world_id,name,model,paused)
                VALUES(%s,%s,%s,'Gemma','fixture',false)
            """, (agent, first, identity.world_id))
        await GenesisState(store, SimpleNamespace(world_id=other_world)).initialize("Lyria-55")

        async def invalid(_):
            return {"bad": "payload"}

        engine = SampleEngine()
        state = EvolutionState(store, identity, engine, invalid)
        await state.initialize()
        region = engine.regions[0]
        assert (await state.ensure(region))["biome"] == "forest"
        assert (await state.read(region))["dnaSource"] == "deterministic"
        assert not (await state.record(region, outsider, "human"))["discovered"]
        assert not (await state.record(region, first, "guest"))["discovered"]
        assert await state.name(region, first, "Pahorek") is None
        assert not await state.propose(region, agent, "motif", "Aethel")
        await state.record(region, first, "human")
        await state.record(region, first, "human")
        await state.record(region, second, "human")
        await state.record(region, agent, "ai")
        assert await state.name(region, outsider, "Není tvůj") is None
        assert await state.name(region, agent, "Gemma") is None
        with pytest.raises(ValueError):
            await state.name(region, first, "<svg>")
        one, two = await asyncio.gather(state.name(region, first, "Pahorek"),
                                        state.name(region, second, "Skalní brána"))
        assert (one is not None) != (two is not None)
        assert not await state.propose(region, agent, "motif", "<svg>")
        assert await state.propose(region, agent, "motif", "Aethel")
        assert not await state.propose(region, agent, "motif", "Lyria")
        assert [x["kind"] for x in await state.history(region)] == ["discovery", "name"]
        outline, = await state.discovered()
        assert outline["name"] == (one or two)["name"]
        other = EvolutionState(store, SimpleNamespace(world_id=other_world), SampleEngine())
        await other.initialize()
        assert await other.discovered() == []
        async with await store.connect() as conn:
            assert await (await conn.execute("SELECT COUNT(*) FROM xlop_evolution_visit")).fetchone() == (3,)
            await conn.execute("UPDATE xlop_companion SET paused=true WHERE id=%s", (agent,))
        assert not await state.propose(region, agent, "landmark", "Kámen")
    asyncio.run(verify())


@pytest.mark.skipif(not os.getenv("XLOP_TEST_OLLAMA_URL"), reason="Enable only against CPU Ollama in a disposable test")
def test_real_local_model_commits_generator_dna(database):
    """Opt-in native Ollama + actual kernel + PostgreSQL round trip."""
    from world.evolution import Evolution, validate_dna

    store, _ = database

    async def verify():
        identity = await prepare(store)
        seed = await GenesisState(store, identity).initialize("Gemma-real-DNA")
        engine = Evolution(seed)
        provider = local_dna_provider(os.environ["XLOP_TEST_OLLAMA_URL"])
        state = EvolutionState(store, identity, engine, provider)
        await state.initialize()
        region = engine.region_at(64, 11)
        dna = await state.ensure(region)
        assert validate_dna(dna) == dna
        assert (await state.read(region))["dnaSource"] == "ollama"
        previous = engine.chunk_at(64, 11).public()
        fresh = Evolution(seed)
        restarted = EvolutionState(store, identity, fresh)
        await restarted.initialize()
        assert await restarted.ensure(region) == dna
        assert fresh.chunk_at(64, 11).public() == previous
    asyncio.run(verify())


def test_concurrent_providers_compare_committed_canonical_neighbours(database):
    store, _ = database

    async def verify():
        identity = await prepare(store)
        await GenesisState(store, identity).initialize("Aethel-89")
        gate = asyncio.Event()
        entered = 0

        async def duplicate_proposal(_):
            nonlocal entered
            entered += 1
            if entered == 2:
                gate.set()
            await gate.wait()
            return {"biome": "wetland"}

        # Separate in-process caches simulate two server processes sharing the
        # DB. Both models really respond; the decision, not inference, locks.
        one = EvolutionState(store, identity, SampleEngine(), duplicate_proposal)
        two = EvolutionState(store, identity, SampleEngine(), duplicate_proposal)
        await one.initialize()
        await two.initialize()
        first, second = one.engine.regions
        await asyncio.gather(one.ensure(first), two.ensure(second))
        first_meta = await one.read(first)
        second_meta = await two.read(second)
        assert sorted([first_meta["dnaSource"], second_meta["dnaSource"]]) == ["deterministic", "ollama"]
        assert {first_meta["biome"], second_meta["biome"]} == {"forest", "wetland"}
        after = EvolutionState(store, identity, SampleEngine())
        await after.initialize()
        assert (await after.ensure(first))["biome"] == first_meta["biome"]
        assert (await after.ensure(second))["biome"] == second_meta["biome"]
    asyncio.run(verify())
