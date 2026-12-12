"""Model output is an inert proposal verified independently of Ollama."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

from world.dream_blueprint import (
    DreamAuthorError, MAX_BODY, MAX_TOKENS, author, author_with_metrics, choose_hint, validate_blueprint,
)


BLUEPRINT = {
    "title": "Hrad v dlani přílivu",
    "biome": "mystic",
    "legend": [
        "Hradní zvon udržoval příliv pod zemí, dokud jeho srdce zrcadlem nevyměnil poslední správce.",
        "Když se příliv přestal vracet, voda ukradla správci stín a svěřila tři znaky jeho svědkům.",
        "Pečeť přijme jejich znaky pouze v pořadí přílivu, než také poslední vzpomínku skryjí vlny.",
    ],
    "sites": [
        {"slot": "east", "name": "Stavidlo", "kind": "cave", "rune": "Sůl",
         "actor": {"name": "Tichá ryba", "kind": "animal", "line": "Sůl přišla poslední a nechala po vodě suchý břeh."}},
        {"slot": "west", "name": "Sad přílivu", "kind": "grove", "rune": "Pramen",
         "actor": {"name": "Rákoska", "kind": "fairy", "line": "Příliv začíná pramenem, ještě než zazpívá zvon."}},
        {"slot": "south", "name": "Kaple stínů", "kind": "chapel", "rune": "Zvon",
         "actor": {"name": "Správce beze stínu", "kind": "ghost", "line": "Zvedl jsem zvon až po prameni, ale sůl tu ještě nebyla."}},
    ],
    "gate": "Studená pečeť",
    "ending": "Správci se vrátil stín. Poprvé po sto zimách zazvonil pod hladinou sám příliv.",
    "order": ["west", "south", "east"],
}


def test_model_can_author_different_topology_cast_and_sequence():
    result = validate_blueprint(BLUEPRINT)
    assert result == BLUEPRINT and result is not BLUEPRINT
    another = deepcopy(result)
    another["title"], another["biome"] = "Dům bez poledne", "snow"
    another["sites"][0]["kind"] = "courtyard"
    another["order"].reverse()
    another["sites"].reverse()
    assert validate_blueprint(another) == another
    assert another["order"] != result["order"]


@pytest.mark.parametrize("mutate", [
    lambda p: p.update(exec="not game data"),
    lambda p: p.update(order=["west", "north", "east"]),
    lambda p: p.update(order=["west", "west", "east"]),
    lambda p: p["sites"][0].update(slot="south"),
    lambda p: p["sites"][0].update(rune="pramen"),
    lambda p: p["sites"][0].update(actor={"kind": "fairy", "name": "Někdo", "line": "Jsem druhá víla v tomto příběhu."}),
    lambda p: p["sites"][0].update(x=4000),
    lambda p: p.update(title="<script>"),
    lambda p: p.update(title="Živá\u202e legenda"),
    lambda p: p.update(title="https://example.test"),
    lambda p: p.update(legend=[p["legend"][0]] * 3),
    lambda p: p.update(ending="p" * 182),
])
def test_semantically_invalid_or_unsafe_blueprints_rejected(mutate):
    value = deepcopy(BLUEPRINT)
    mutate(value)
    with pytest.raises(ValueError):
        validate_blueprint(value)


def test_normalization_preserves_czech_and_rejects_casefold_equivalent_runes():
    value = deepcopy(BLUEPRINT)
    value["title"] = "  Ostry\u0301 sen  "
    assert validate_blueprint(value)["title"] == "Ostrý sen"
    value["sites"][0]["rune"] = "Zvon"
    value["sites"][2]["rune"] = "Ｚｖｏｎ"
    with pytest.raises(ValueError):
        validate_blueprint(value)


async def remote(body, request, *, response_head=None, timeout=None):
    """The actual loopback author uses bounded sockets; this is a fake Ollama."""
    received = []

    async def open_(reader, writer):
        try:
            head = (await reader.readuntil(b"\r\n\r\n")).decode()
            size = int(next(row.split(": ", 1)[1] for row in head.splitlines() if row.startswith("Content-Length")))
            received.append((head.splitlines()[0], json.loads(await reader.readexactly(size))))
            if timeout:
                await asyncio.sleep(timeout)
            elif response_head is None:
                writer.write(f"HTTP/1.1 200 OK\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
            else:
                writer.write(response_head + body)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async with await asyncio.start_server(open_, "127.0.0.1", 0) as listener:
        endpoint = f"http://127.0.0.1:{listener.sockets[0].getsockname()[1]}"
        result = await request(endpoint)
        return result, received


def ollama_response(response=None, **extra):
    if response is None:
        response = json.dumps(BLUEPRINT, ensure_ascii=False)
    return json.dumps({"done": True, "done_reason": "stop", "response": response,
                       "eval_count": 518, "load_duration": 190_000, **extra}).encode()


def test_authoring_one_request_checks_budget_and_reports_provenance():
    result, requests = asyncio.run(remote(ollama_response(context=[210567] * 2590),
                                         lambda url: author_with_metrics(url, "rain42")))
    plan, metrics = result
    assert plan == BLUEPRINT
    assert len(requests) == 1
    route, packet = requests[0]
    assert route == "POST /api/generate HTTP/1.1"
    assert packet["model"] == "gemma4:e2b" and packet["think"] is False and packet["stream"] is False
    assert packet["format"]["additionalProperties"] is False
    assert packet["options"]["num_predict"] == MAX_TOKENS and packet["options"]["num_thread"] == 2
    assert metrics["model"] == "gemma4:e2b" and metrics["calls"] == 1 and metrics["eval_count"] == 518
    assert metrics["wall_seconds"] >= 0


@pytest.mark.parametrize("body, head", [
    (b"", b"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1:8080/\r\nContent-Length: 0\r\n\r\n"),
    (b"", f"HTTP/1.1 200 OK\r\nContent-Length: {MAX_BODY+1}\r\n\r\n".encode()),
    (b'{"done":true,"done_reason":"length","response":""}', None),
    (ollama_response('{"title":"duplicate","title":"keys"}'), None),
    (b'{"done":false,"done":true,"response":""}', None),
])
def test_provider_does_not_retry_or_publish_invalid_output(body, head):
    async def request(url):
        with pytest.raises(DreamAuthorError):
            await author(url, "test-void")

    _, requests = asyncio.run(remote(body, request, response_head=head))
    assert len(requests) == 1


@pytest.mark.parametrize("host", [
    "http://localhost:11434", "http://127.1:11434", "http://10.77.0.3:11434",
    "https://127.0.0.1:11434", "http://127.0.0.1:11434/path", "http://127.0.0.1:11434?x=1",
    "http://127.0.0.1:11434@localhost:11434", "http://127.0.0.1:99999",
])
def test_provider_requires_numeric_loopback(host):
    with pytest.raises(ValueError):
        asyncio.run(author(host, "some-seed"))


def test_hint_uses_only_world_supplied_options_and_a_short_budget():
    candidates = ("Podívej se ke kapli.", "Zeptej se svědka u kaple.")
    index, requests = asyncio.run(remote(ollama_response('{"index":1}'),
                                        lambda url: choose_hint(url, "gemma4:e2b", candidates)))
    assert index == 1
    _, packet = requests[0]
    assert json.loads(packet["prompt"]) == list(candidates)
    assert packet["format"]["properties"]["index"]["enum"] == [0, 1]
    assert packet["options"]["num_predict"] <= 12 and packet["think"] is False
    for invalid in ('{"index":true}', '{"index":4}', '{"index":1,"text":"teleport"}'):
        fallback, _ = asyncio.run(remote(ollama_response(invalid),
                                         lambda url: choose_hint(url, "gemma4:e2b", candidates)))
        assert fallback is None


def test_standalone_smoke_prints_only_validated_blueprint_and_metrics():
    cli = Path(__file__).resolve().parents[2] / "tools/dream_smoke.py"

    async def request(url):
        command = await asyncio.create_subprocess_exec(
            sys.executable, str(cli), "--url", url, "--seed", "smoke-test",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        out, err = await command.communicate()
        assert command.returncode == 0, err
        return json.loads(out), json.loads(err)

    (plan, metrics), requests = asyncio.run(remote(ollama_response(), request))
    assert plan == BLUEPRINT and metrics["calls"] == len(requests) == 1


def test_optional_chunked_ollama_delivery_uses_one_request():
    payload = ollama_response()
    parts = (payload[:47], payload[47:])
    body = b"".join(f"{len(part):x}\r\n".encode() + part + b"\r\n" for part in parts) + b"0\r\n\r\n"
    plan, requests = asyncio.run(remote(body, lambda url: author(url, "memo"),
                                        response_head=b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n"))
    assert plan == BLUEPRINT and len(requests) == 1


def test_slow_provider_closes_request_without_retry(monkeypatch):
    from world import dream_blueprint

    monkeypatch.setattr(dream_blueprint, "TIMEOUT", .015)

    async def request(url):
        with pytest.raises(DreamAuthorError):
            await author(url, "timeout")

    _, requests = asyncio.run(remote(b"", request, timeout=.2))
    assert len(requests) == 1


def test_bad_hint_uses_deterministic_caller_fallback_without_opening_network(monkeypatch):
    from world import dream_blueprint

    async def forbidden(*args, **kwargs):
        pytest.fail("Unsafe hint input hit provider boundary")

    monkeypatch.setattr(dream_blueprint, "_generate", forbidden)
    assert asyncio.run(choose_hint("http://127.0.0.1:11434", "gemma4:e2b", ("Dívej se.", "<img>"))) is None


def test_optional_castle_mode_accepts_bounded_gemma_design_only_when_requested():
    variant = {**BLUEPRINT,"castle":{"version":1,"style":"bastion"}}
    body = ollama_response(json.dumps(variant,ensure_ascii=False))
    result,requests = asyncio.run(remote(body,lambda url:author_with_metrics(url,"castle-v1",castle=True)))
    assert result[0]==variant
    assert len(requests)==1
    assert requests[0][1]["format"]["properties"]["castle"]["properties"]["style"]["enum"]==[
        "citadel","spire","bastion"]
    assert requests[0][1]["options"]["num_predict"]==MAX_TOKENS

    async def strict(url):
        with pytest.raises(DreamAuthorError):
            await author_with_metrics(url,"castle-v1")
    asyncio.run(remote(body,strict))


@pytest.mark.parametrize("design",[{"version":True,"style":"spire"},{"version":1,"style":"anything"},
                                  {"version":1,"style":"spire","height":500}])
def test_local_model_cannot_supply_geometry_or_unversioned_design(design):
    body = ollama_response(json.dumps({**BLUEPRINT,"castle":design},ensure_ascii=False))
    async def run(url):
        with pytest.raises(DreamAuthorError):
            await author_with_metrics(url,"castle-v1",castle=True)
    asyncio.run(remote(body,run))
