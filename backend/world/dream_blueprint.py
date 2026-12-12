"""Constrained, inert Dream Engine proposals from one local Ollama call.

The model proposes a story and which legal landmarks, actors and clues it wants.
Coordinates, collision, action effects and persistence belong to the compiler
and game server. This module has no game-state or database access.
"""
from __future__ import annotations

import asyncio
from hashlib import sha256
import json
import re
import time
import unicodedata
from urllib.parse import urlsplit

BIOMES = ("forest", "mystic", "mountain", "snow")
SLOTS = ("west", "east", "south")
SITE_KINDS = ("grove", "cave", "chapel", "courtyard")
ACTOR_KINDS = ("ghost", "fairy", "animal")
CASTLE_STYLES = ("citadel", "spire", "bastion")
MODEL = "gemma4:e2b"
TIMEOUT = 180
MAX_BODY = 32768   # Includes Ollama's optional token-context array.
MAX_HEADER = 8192
MAX_RECIPE = 8192
MAX_TOKENS = 1152
MAX_CONTEXT = 3072
_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,47}", re.ASCII)
_SEED = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}", re.ASCII)
_BAD_TEXT = re.compile(r"[<>`]|https?://|www\.", re.IGNORECASE)


class DreamAuthorError(RuntimeError):
    """The local provider did not return a publishable blueprint."""


def _text(low, high):
    return {"type": "string", "minLength": low, "maxLength": high}


def _choice(values):
    return {"type": "string", "enum": list(values)}


def _object(**fields):
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


def _three(item):
    return {"type": "array", "items": item, "minItems": 3, "maxItems": 3}


SCHEMA = _object(
    title=_text(3, 48),
    biome=_choice(BIOMES),
    legend=_three(_text(45, 220)),
    sites=_three(_object(
        name=_text(2, 40),
        slot=_choice(SLOTS),
        kind=_choice(SITE_KINDS),
        actor=_object(name=_text(2, 36), kind=_choice(ACTOR_KINDS), line=_text(12, 144)),
        rune=_text(1, 24),
    )),
    gate=_text(2, 36),
    ending=_text(30, 180),
    order=_three(_choice(SLOTS)),
)


CASTLE_SCHEMA = _object(version={"type": "integer", "enum": [1]}, style=_choice(CASTLE_STYLES))
BLUEPRINT_WITH_CASTLE = _object(**SCHEMA["properties"], castle=CASTLE_SCHEMA)


def validate_castle(value) -> dict:
    if (type(value) is not dict or set(value) != {"version", "style"} or
        type(value["version"]) is not int or value["version"] != 1 or
        type(value["style"]) is not str or value["style"] not in CASTLE_STYLES):
        raise ValueError("Unsupported castle kit")
    return {"version":1,"style":value["style"]}


def split_blueprint(value):
    """Validate opt-in design separately so classic v1 JSON remains deployable."""
    if type(value) is dict and "castle" in value:
        castle = validate_castle(value["castle"])
        return validate_blueprint({key: val for key,val in value.items() if key != "castle"}), castle
    return validate_blueprint(value), None


def _check(rule, value):
    kind = rule["type"]
    if kind == "object":
        if type(value) is not dict or set(value) != set(rule["required"]):
            raise ValueError("Missing or unsupported blueprint field")
        return {key: _check(item, value[key]) for key, item in rule["properties"].items()}
    if kind == "array":
        if type(value) is not list or len(value) != 3:
            raise ValueError("Blueprint arrays must have exactly three entries")
        return [_check(rule["items"], item) for item in value]
    if type(value) is not str:
        raise ValueError("Blueprint text must be a string")
    if "enum" in rule:
        if value not in rule["enum"]:
            raise ValueError("Unsupported blueprint vocabulary")
        return value
    if len(value) > rule["maxLength"] or any(unicodedata.category(c)[0] == "C" for c in value):
        raise ValueError("Blueprint text is too long or contains control characters")
    clean = unicodedata.normalize("NFC", value.strip())
    if (not rule["minLength"] <= len(clean) <= rule["maxLength"]
            or not any(c.isalnum() for c in clean) or _BAD_TEXT.search(clean)):
        raise ValueError("Blueprint text is empty, the wrong length, or contains markup or a link")
    return clean


def _fold(value):
    return unicodedata.normalize("NFKC", value).casefold()


def validate_blueprint(value) -> dict:
    """Return a new, NFC-normalized blueprint or raise ValueError; never repair semantics.

    A closed set of three distinct locations, actors, clues and ordered references
    guarantees a well-formed solution graph. Actual spatial reachability is checked
    separately during deterministic compilation before publication.
    """
    plan = _check(SCHEMA, value)
    sites = plan["sites"]
    if ({site["slot"] for site in sites} != set(SLOTS)
            or set(plan["order"]) != set(SLOTS)
            or {site["actor"]["kind"] for site in sites} != set(ACTOR_KINDS)):
        raise ValueError("Each clue site, solution reference and actor role must occur exactly once")
    if any(not all(c in " -" or c.isdecimal() or c.isalpha() and
                       unicodedata.name(c, "").startswith("LATIN ") for c in site["rune"])
           or len(site["rune"].split()) > 2 for site in sites):
        raise ValueError("Rune labels must be readable short names")
    for labels in ([site["rune"] for site in sites], [site["name"] for site in sites],
                   [site["actor"]["name"] for site in sites], plan["legend"]):
        if len({_fold(label) for label in labels}) != len(labels):
            raise ValueError("Blueprint contains an ambiguous or duplicated label")
    return plan


def _unique_pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("Duplicate JSON field")
        out[key] = value
    return out


def _json(raw):
    return json.loads(raw, object_pairs_hook=_unique_pairs)


def _target(url, model, seed):
    if (not isinstance(url, str) or not re.fullmatch(r"http://(?:127\.0\.0\.1|\[::1\]):[0-9]{1,5}/?", url)
            or not isinstance(model, str) or not _MODEL.fullmatch(model)
            or not isinstance(seed, str) or not _SEED.fullmatch(seed)):
        raise ValueError("Dream authoring requires a numeric loopback URL, a model label and an opaque seed")
    endpoint = urlsplit(url)
    if not 1 <= (endpoint.port or 0) <= 65535:
        raise ValueError("Invalid local Ollama port")
    return endpoint


async def _response(reader):
    fields = (await reader.readuntil(b"\r\n\r\n"))[:-4].split(b"\r\n")
    if not re.fullmatch(rb"HTTP/1\.[01] 200(?: .*)?", fields[0]):
        raise ValueError("Local model did not return HTTP 200")
    headers = {}
    for field in fields[1:]:
        key, value = field.split(b":", 1)
        key = key.strip().lower()
        if key in headers:
            raise ValueError("Duplicate provider response header")
        headers[key] = value.strip()
    encoding = headers.get(b"transfer-encoding")
    length = headers.get(b"content-length")
    if encoding is not None:
        if encoding.lower() != b"chunked" or length is not None:
            raise ValueError("Unsupported response framing")
        body = bytearray()
        for _ in range(256):
            line = await reader.readline()
            if not re.fullmatch(rb"[0-9a-fA-F]{1,8}\r\n", line):
                raise ValueError("Invalid provider response chunk")
            size = int(line[:-2], 16)
            if not size:
                return bytes(body)
            if size > MAX_BODY - len(body):
                raise ValueError("Oversized provider response")
            body.extend(await reader.readexactly(size))
            if await reader.readexactly(2) != b"\r\n":
                raise ValueError("Invalid provider response chunk delimiter")
        raise ValueError("Too many provider response chunks")
    if length is not None:
        if not re.fullmatch(rb"[0-9]{1,8}", length) or int(length) > MAX_BODY:
            raise ValueError("Oversized or invalid provider content length")
        return await reader.readexactly(int(length))
    body = bytearray()
    while part := await reader.read(MAX_BODY + 1 - len(body)):
        body.extend(part)
        if len(body) > MAX_BODY:
            raise ValueError("Oversized provider response")
    return bytes(body)


SYSTEM = (
    "Jsi autorkou světa Echo. Napiš původní českou fantasy záhadu. Odpověz jediným kompaktním JSON "
    "podle schématu. Nepiš kód, odkazy, značky, souřadnice ani příkazy. Žádné nové řádky uvnitř textů."
)
PROMPT = (
    "Vymysli jméno hradu, jeho zapečetěné brány a tři různá místa na západě (west), východě (east) "
    "a jihu (south). Na každém žije jiný svědek: duch (ghost), víla (fairy) a zvíře (animal). "
    "Každý má své jméno a stručný výrok. Každému místu patří jediná odlišná pojmenovaná runa: "
    "napiš její český název obyčejnými písmeny, nejvýš dvě slova, žádné grafické symboly. "
    "Výroky svědků naznačují pořadí run. Pole order obsahuje west, east a south každé právě jednou "
    "v pořadí řešení. Legend má tři samostatné dokončené české věty: vznik, skutečný konflikt, "
    "význam run (asi 70–125 znaků na větu). Ending je důsledek odemčení brány (asi 60–100 znaků). "
    "Nepřidávej předměty nutné k řešení, boj ani úkoly, které hra neumí."
)


async def _generate(target, request, timeout):
    request = json.dumps(request).encode("utf-8")
    async def exchange():
        reader, writer = await asyncio.open_connection(target.hostname, target.port, limit=MAX_HEADER)
        try:
            writer.write((
                f"POST /api/generate HTTP/1.1\r\nHost: {target.netloc}\r\n"
                f"Content-Type: application/json\r\nContent-Length: {len(request)}\r\n"
                "Connection: close\r\n\r\n"
            ).encode("ascii") + request)
            await writer.drain()
            return _json(await _response(reader))
        finally:
            writer.close()

    payload = await asyncio.wait_for(exchange(), timeout)
    if (type(payload) is not dict or payload.get("done") is not True
            or payload.get("done_reason") not in (None, "stop")
            or type(payload.get("response")) is not str
            or len(payload["response"].encode("utf-8", "surrogatepass")) > MAX_RECIPE):
        raise ValueError("Model did not finish its structured output")
    return payload


_PROVIDER_ERRORS = (OSError, EOFError, ValueError, RecursionError, asyncio.TimeoutError, asyncio.LimitOverrunError)


async def author_with_metrics(url: str, seed: str, model: str = MODEL, *, castle=False) -> tuple[dict, dict]:
    """Author once. Direct loopback, no network/credential discovery, retries or redirects."""
    target = _target(url, model, seed)
    numeric_seed = int.from_bytes(sha256(seed.encode("ascii")).digest()[:4], "big") & 0x7fffffff
    request = {
        "model": model, "stream": False, "think": False,
        "format": BLUEPRINT_WITH_CASTLE if castle else SCHEMA, "keep_alive": "1m",
        "system": SYSTEM, "prompt": PROMPT + (
            " Podle významu hradu vyber castle.version 1 a architektonický kit castle.style: "
            "citadel (monumentální obrana), spire (magické štíhlé věže), "
            "bastion (široké opevnění). Jen tato dvě pole, žádné souřadnice." if castle else ""),
        "options": {"seed": numeric_seed, "temperature": 0.72, "num_predict": MAX_TOKENS,
                    "num_ctx": MAX_CONTEXT, "num_thread": 2},
    }
    started = time.monotonic()
    try:
        payload = await _generate(target, request, TIMEOUT)
        raw = _json(payload["response"])
        if castle:
            plan, design = split_blueprint(raw)
            if design is None:
                raise ValueError("Missing opt-in castle kit")
            plan["castle"] = design
        else:
            plan = validate_blueprint(raw)
    except _PROVIDER_ERRORS:
        # Never log model text or provider bodies. Failure is explicit and
        # leaves normal geography alone; a fixture is not advertised as AI.
        raise DreamAuthorError("Local Ollama did not complete a valid Dream blueprint") from None
    metrics = {"model": model, "calls": 1, "wall_seconds": round(time.monotonic() - started, 3)}
    for key in ("eval_count", "prompt_eval_count", "load_duration", "eval_duration", "total_duration"):
        if type(payload.get(key)) is int and 0 <= payload[key] <= 180_000_000_000:
            metrics[key] = payload[key]
    return plan, metrics


async def author(url: str, seed: str, model: str = MODEL) -> dict:
    """Return only the validated proposal; use author_with_metrics for provenance."""
    plan, _ = await author_with_metrics(url, seed, model)
    return plan


async def choose_hint(url: str, model: str, candidates: tuple[str, ...]) -> int | None:
    """Select a legal server-supplied hint. Never emit generated prose or game actions."""
    if type(candidates) is not tuple or not 2 <= len(candidates) <= 3:
        return None
    try:
        target = _target(url, model, "hint")
        lines = [_check(_text(1, 256), candidate) for candidate in candidates]
        if len(set(lines)) != len(lines):
            return None
        acceptable = list(range(len(lines)))
        request = {
            "model": model, "stream": False, "think": False, "keep_alive": "1m",
            "system": "Choose the best clear hint from the authorized options. Return just a JSON index.",
            "prompt": json.dumps(lines, ensure_ascii=False),
            "format": _object(index={"type": "integer", "enum": acceptable}),
            "options": {"temperature": 0, "num_predict": 12, "num_ctx": 1024, "num_thread": 2},
        }
        payload = await _generate(target, request, 4)
        result = _json(payload["response"])
        if (type(result) is dict and set(result) == {"index"}
                and type(result["index"]) is int and result["index"] in acceptable):
            return result["index"]
    except _PROVIDER_ERRORS:
        pass
    return None
