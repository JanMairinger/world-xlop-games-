"""One real Gemma lifecycle on a disposable loopback test world, no player sockets."""
import asyncio
import json
import os
import resource
import sys
import time
from unittest.mock import patch

from mind_acceptance import mind, mind_bridge
from mind_live import seed
from test_imagination import persona
from test_isolation import safe_origin
from test_life import AUTONOMY, CHRONICLE, result, task
from test_profiles_ai import BASE
import xlop_bridge as bridge


def run(number):
    safe_origin(BASE)
    assert os.environ.get("XLOP_EMPTY_MIND_FIXTURE") == "1"
    endpoint = bridge.origin(os.environ["XLOP_E2E_OLLAMA_URL"], provider=True)
    owner, _, actor, lease = persona(f"Gemma Echo {number}")
    seed(actor, (90, 35, 25, 20, 69))
    owner.success("PUT", AUTONOMY, {"enabled": True})
    turns = bridge.LocalTurns("ollama", endpoint, "gemma3:1b", None, None)
    native = bridge.json_post
    inference = []
    start = time.monotonic()

    def log(**fields):
        print(json.dumps({"elapsed": round(time.monotonic()-start, 3), **fields},
                         ensure_ascii=False), flush=True)

    def choose(offer, socket):
        _, _, context = bridge._wire_packet(json.dumps(offer), 3)
        ids = [c["id"] for c in context["choices"]]
        assert ids and not {"rest", "wait"}.intersection(ids)
        async def measured(url, payload, **kw):
            started = time.monotonic()
            payload = payload | {"options": payload["options"] | {"seed": 4100 + number}}
            response = await native(url, payload, **kw)
            data = response[1]
            inference.append(round(time.monotonic()-started, 3))
            log(model_seconds=inference[-1], prompt_tokens=data.get("prompt_eval_count"), output_tokens=data.get("eval_count"))
            return response
        with patch.object(bridge, "json_post", measured):
            selected = asyncio.run(turns(context, mode="goal"))
        outcome = result(socket, offer, selected)
        log(event="choice", selected=selected, outcome=outcome, options=ids, fatigue=context["mind"]["scores"]["fatigue"])
        return outcome

    try:
        with mind_bridge(lease) as socket:
            assert choose(task(socket, "goal"), socket) == "applied"
            recovery_start = None
            previous = None
            while time.monotonic() - start < 280:
                status = mind(owner)
                phase, fatigue = status["phase"], status["scores"]["fatigue"]
                if (phase, fatigue) != previous:
                    log(event="phase", phase=phase, fatigue=fatigue, goal=status["goal"])
                    previous = phase, fatigue
                if phase == "recovering":
                    recovery_start = recovery_start or time.monotonic()
                    assert status["goal"] in {"Odpočinek", None}
                if recovery_start is not None and phase == "active":
                    log(event="resumed", rest_seconds=round(time.monotonic()-recovery_start, 3), fatigue=fatigue)
                    assert fatigue <= 22  # A resumed route can already have taken one step.
                    break
                time.sleep(.8)
            else:
                raise RuntimeError("The rest cycle never completed")
            assert choose(task(socket, "goal", timeout=140), socket) == "applied"
            facts = [row for row in owner.success("GET", CHRONICLE)["entries"] if row["actor_id"] == actor]
            assert sum(row["kind"] == "rest" for row in facts) == 1
            assert any(row["kind"] == "visit" for row in facts)
            log(event="complete", model_calls=len(inference), rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                client_cpu=time.process_time(), events=[row["kind"] for row in facts])
    finally:
        owner.success("PUT", AUTONOMY, {"enabled": False})


if __name__ == "__main__":
    run(int(sys.argv[1]))
