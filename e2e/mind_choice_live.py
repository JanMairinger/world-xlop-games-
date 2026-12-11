"""Consecutive, real model decisions in one expressly disposable local world.

Run once per arm with fresh PostgreSQL databases. No player game sockets.
The baseline is an exact checked-out Bridge file; the server stays the same.
"""
import asyncio
import importlib.util
import json
import os
from pathlib import Path
import resource
import sys
import time
from unittest.mock import patch
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler

from mind_live import seed
from mind_acceptance import mind, mind_bridge
from test_imagination import persona
from test_isolation import safe_origin
from test_life import AUTONOMY, CHRONICLE, result
from test_multiplayer import wait_message
from test_profiles_ai import BASE

MODEL = "gemma3:1b"


def load_bridge(file):
    spec = importlib.util.spec_from_file_location("choice_bridge", file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def run(which, file, turns):
    safe_origin(BASE)
    dsn = os.environ["XLOP_MIND_TEST_DSN"]
    url = os.environ["XLOP_E2E_OLLAMA_URL"]
    if (os.getenv("XLOP_EMPTY_MIND_FIXTURE") != "1" or urlsplit(dsn).hostname != "127.0.0.1"
            or urlsplit(url).hostname != "127.0.0.1" or not 1 <= turns <= 50):
        raise SystemExit("Expected an explicitly disposable loopback test, 1–50 goal turns.")
    b = load_bridge(file)
    url = b.origin(url, provider=True)
    opener = build_opener(ProxyHandler({}))
    with opener.open(url + "/api/tags", timeout=5) as response:
        model = next(a for a in json.load(response)["models"] if a["name"] == MODEL)
    owner, _, actor, lease = persona("Gemma z Echo")
    seed(actor, (67, 52, 3, 0, 0))
    owner.success("PUT", AUTONOMY, {"enabled": True})
    adapter = b.LocalTurns("ollama", url, MODEL, None, None)
    native = b.json_post
    start, start_cpu = time.monotonic(), time.process_time()
    print(json.dumps({"arm": which, "model": MODEL, "digest": model["digest"], "turns": turns,
                      "mode": "native game clock, no players", "start_scores": [67, 52, 3, 0, 0]}), flush=True)
    try:
        with mind_bridge(lease) as socket:
            index = 0
            while index < turns:
                packet = wait_message(socket, "context", timeout=170)
                parsed = b._wire_packet(json.dumps(packet), 3)
                assert parsed is not None
                _, mode, context = parsed
                scores = context.get("mind", {}).get("scores")
                if mode == "goal":
                    assert scores is not None
                    assert {"rest", "wait"} <= {c["id"] for c in context["choices"]}
                    index += 1
                calls = []
                turn_seed = 38200 + index

                async def measured(url, payload, **kw):
                    payload = payload | {"options": payload["options"] | {"seed": turn_seed}}
                    began = time.monotonic()
                    info = {"offered": payload["format"].get("properties", {}).get("goal_id", {}).get("enum")}
                    calls.append(info)
                    status, raw = await native(url, payload, **kw)
                    info.update(seconds=round(time.monotonic() - began, 3),
                                prompt_tokens=raw.get("prompt_eval_count"), output_tokens=raw.get("eval_count"))
                    return status, raw

                with patch.object(b, "json_post", measured):
                    action = asyncio.run(adapter(context, mode=mode))
                outcome = result(socket, packet, action)
                print(json.dumps({"index": index, "mode": mode, "scores": scores,
                                  "last": context.get("mind", {}).get("last"), "seed": turn_seed,
                                  "choice": action.get("goal_id", action["type"]), "result": outcome, "calls": calls,
                                  "elapsed_s": round(time.monotonic() - start, 3)}), flush=True)
        history = owner.success("GET", CHRONICLE)["entries"]
        assert mind(owner)["savedAt"]
        print(json.dumps({"seconds": round(time.monotonic() - start, 3),
                          "client_cpu_s": round(time.process_time() - start_cpu, 3),
                          "client_peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                          "chronicle_kinds": [e["kind"] for e in history if e["actor_id"] == actor]}), flush=True)
    finally:
        owner.success("PUT", AUTONOMY, {"enabled": False})


if __name__ == "__main__":
    arm, script, count = sys.argv[1:]
    run(arm, Path(script), int(count))
