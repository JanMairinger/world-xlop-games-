"""Loopback CPU Gemma: matched changes to order, prompt and recent activity."""
import asyncio
import itertools
import json
import os
from pathlib import Path
import random
import sys
import time
from unittest.mock import patch
from urllib.parse import urlsplit

from mind_choice_live import MODEL, load_bridge
import xlop_bridge as candidate
from world import planner
from world.map_data import DEFAULT_WORLD_PATH, load_world

STATES = {
    "curious": (90, 52, 3, 0, 0),
    "tired": (20, 52, 3, 0, 94),
    "mixed": (57, 55, 30, 25, 45),
    "blocked": (90, 52, 3, 0, 0),
}
SEEDS = (38011, 38012, 38013)


async def run(old, url):
    world = load_world(DEFAULT_WORLD_PATH)
    passive = [{"id": "rest", "label": "Odpočinout si"}, {"id": "wait", "label": "Zůstat v klidu"}]
    reachable = [planner.public_choice(site) for site in planner.choices(world, (14, 15))
                 if site.id != "rest"]
    assert reachable
    native = old.json_post
    cases = list(itertools.product(STATES, (False, True), (False, True), (False, True), SEEDS))
    random.Random(38).shuffle(cases)
    for state, neutral, last_rest, reorder, seed in cases:
        choices = passive[:] + ([] if state == "blocked" else reachable)
        if reorder:
            pivot = 1 if len(choices) == 2 else 2
            choices = choices[pivot:] + choices[:pivot]
        scores = dict(zip(("curiosity", "creativity", "social", "safety", "fatigue"), STATES[state]))
        mind = {"scores": scores, "last": "rest" if last_rest else None}
        ctx = {"name": "Gemma", "world": "Echo", "personality": "", "choices": choices, "mind": mind}
        calls = []

        async def measured(url, payload, **kw):
            # Real inference for every cell. Baseline Bridge validates each
            # output; change only the inputs being tested, never the action.
            payload = payload | {"options": payload["options"] | {"seed": seed}}
            if neutral:
                system, prompt = candidate._mind_goal_input(mind, choices)
                if last_rest:
                    # Add only the factual label back to the neutral prompt.
                    prompt = prompt.replace("\nMožnosti: ", " Poslední činnost: odpočinek.\nMožnosti: ")
                payload |= {"system": system, "prompt": prompt}
            before = time.monotonic()
            info = {}
            calls.append(info)
            status, raw = await native(url, payload, **kw)
            info.update(seconds=round(time.monotonic() - before, 3),
                        prompt_tokens=raw.get("prompt_eval_count"), output_tokens=raw.get("eval_count"))
            return status, raw

        with patch.object(old, "json_post", measured):
            action = await old.propose(ctx, "ollama", url, MODEL, None, focus="goal")
        assert len(calls) == 1
        print(json.dumps({"state": state, "neutral": neutral, "last_rest": last_rest, "reorder": reorder,
                          "seed": seed, "offered": [c["id"] for c in choices],
                          "choice": action.get("goal_id", action["type"]), **calls[0]}), flush=True)


if __name__ == "__main__":
    endpoint = os.environ["XLOP_E2E_OLLAMA_URL"]
    if urlsplit(endpoint).hostname != "127.0.0.1":
        raise SystemExit("Require a local, disposable CPU Ollama.")
    baseline = load_bridge(Path(sys.argv[1]))
    asyncio.run(run(baseline, baseline.origin(endpoint, provider=True)))
