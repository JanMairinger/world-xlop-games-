"""Actual local Gemma with two synthetic companions; never opens a game player socket."""
import asyncio
import json
import os
import time
from unittest.mock import patch
from urllib.parse import urlsplit

import psycopg

from mind_acceptance import mind, mind_bridge
from test_imagination import persona
from test_isolation import safe_origin
from test_life import AUTONOMY, CHRONICLE, result, task
from test_profiles_ai import BASE
import xlop_bridge as bridge

UNITS = 60_000
MODEL = "gemma3:1b"


def seed(actor, values):
    dsn = os.environ["XLOP_MIND_TEST_DSN"]
    if os.environ.get("XLOP_EMPTY_MIND_FIXTURE") != "1" or urlsplit(dsn).hostname != "127.0.0.1":
        raise RuntimeError("The live proof must use an explicitly isolated localhost PostgreSQL fixture")
    with psycopg.connect(dsn) as conn:
        row = conn.execute("SELECT id FROM xlop_companion WHERE id=%s", (actor,)).fetchone()
        assert row
        conn.execute("""
            INSERT INTO xlop_mind_state(world_id,actor_id,units,seen,events)
            SELECT world_id,id,%s,ARRAY[]::text[],ARRAY[]::text[] FROM xlop_companion WHERE id=%s
        """, ([v * UNITS for v in values], actor))


def infer(model_url, context, seed_no):
    captured = []
    native = bridge.json_post

    async def measured(url, payload, **kwargs):
        config = payload | {"options": payload["options"] | {"seed": seed_no}}
        before = time.monotonic()
        status, response = await native(url, config, **kwargs)
        captured.append({"seconds": round(time.monotonic()-before, 3),
                         "prompt_tokens": response.get("prompt_eval_count"), "output_tokens": response.get("eval_count")})
        return status, response

    with patch.object(bridge, "json_post", measured):
        choice = asyncio.run(bridge.propose(context, "ollama", model_url, MODEL, None, focus="goal"))
    return choice, captured


def run_case(label, values, seeds, want, model_url):
    events = []
    for trial, seed_no in enumerate(seeds):
        owner, _, actor, lease = persona(f"Gemma {label} {trial}")
        seed(actor, values)
        owner.success("PUT", AUTONOMY, {"enabled": True})
        with mind_bridge(lease) as socket:
            offer = task(socket, "goal")
            ctx = offer["context"]
            assert "mind" in ctx and {x["id"] for x in ctx["choices"]} >= {"rest", "wait"}
            parsed = bridge._wire_packet(json.dumps(offer), 3)
            assert parsed and parsed[1] == "goal"
            choice, measurements = infer(model_url, parsed[2], seed_no)
            goal = choice.get("goal_id")
            selected = ("rest" if goal == "rest" else "visit" if goal not in {None, "wait"} else "idle")
            status = result(socket, offer, choice)
            record = {"case": label, "seed": seed_no, "scores": ctx["mind"]["scores"], "choice": choice,
                      "status": status, "calls": measurements}
            print(json.dumps(record, ensure_ascii=False), flush=True)
            events.append(record)
            if selected != want or status != "applied":
                owner.success("PUT", AUTONOMY, {"enabled": False})
                continue
            if want == "rest":
                initial = mind(owner)
                assert initial["goal"] == "Odpočinek" and initial["last"] == "rest"
                # Let the server simulate rest, without another model call.
                task(socket, "goal", timeout=56)
                final = mind(owner)
                assert final["scores"]["fatigue"] < initial["scores"]["fatigue"], (initial, final)
            else:
                deadline = time.monotonic() + 85
                while time.monotonic() < deadline:
                    rows = owner.success("GET", CHRONICLE)["entries"]
                    if any(row["actor_id"] == actor and row["kind"] == want for row in rows):
                        break
                    time.sleep(.8)
                else:
                    raise RuntimeError("The real model's chosen activity did not complete")
                final = mind(owner)
                assert final["last"] == "visit"
            facts = [row for row in owner.success("GET", CHRONICLE)["entries"]
                     if row["actor_id"] == actor and row["kind"] == want]
            assert facts
            owner.success("PUT", AUTONOMY, {"enabled": False})
            print(json.dumps({"completed": want, "place": facts[0]["place"], "final": final["scores"],
                              "model_calls_total_for_case": sum(len(e["calls"]) for e in events)},
                             ensure_ascii=False), flush=True)
            return
    raise RuntimeError(f"No {want} selected by the real model in {len(seeds)} seeded trials")


if __name__ == "__main__":
    safe_origin(BASE)
    endpoint = bridge.origin(os.environ["XLOP_E2E_OLLAMA_URL"], provider=True)
    # Same identity/personality template and legal choices, two synthetic starting scores.
    run_case("průzkum", (98, 35, 25, 20, 0), (1, 0, 2), "visit", endpoint)
    run_case("odpočinek", (10, 35, 25, 20, 99), (0, 1, 2), "rest", endpoint)
