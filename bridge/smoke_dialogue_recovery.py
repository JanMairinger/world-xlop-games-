#!/usr/bin/env python3
"""Real CPU Gemma regression using a synthetic history, never a world or dialogue log."""
import argparse
import asyncio
import json
from time import perf_counter
from unittest.mock import patch

import xlop_bridge as bridge

DIALOGUE = {
    "world": "Echo (XLOP WORLD)", "name": "Gemma",
    "personality": "Strážkyně Echo; na jejím nebi plují stříbrné mraky.",
    "history": [{"role": role, "text": text} for role, text in (
        ("human", "Kolik dní má rok na planetě Echo?"),
        ("ai", "365"),
        ("human", "Kolik má planeta měsíců?"),
        ("ai", "365"),
        ("human", "Popiš noční oblohu nad Echo."),
    )],
}


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-url", default="http://127.0.0.1:11434")
    parser.add_argument("--model", default="gemma3:1b")
    parser.add_argument("--seed", type=int, default=42, help="Ollama seed used by this test only")
    args = parser.parse_args()
    url = bridge.origin(args.model_url, provider=True)
    native = bridge.json_post
    attempts = []

    async def measured(url, payload, **kwargs):
        payload = payload | {"options": payload["options"] | {"seed": args.seed}}
        started = perf_counter()
        status, response = await native(url, payload, **kwargs)
        if not isinstance(response, dict):
            response = {}
        attempts.append({
            "http_status": status, "seconds": round(perf_counter() - started, 3),
            "output_tokens": response.get("eval_count"), "input_tokens": response.get("prompt_eval_count"),
            "response": response.get("response"),
        })
        return status, response

    with patch.object(bridge, "json_post", measured):
        result = await bridge.propose(DIALOGUE, "ollama", url, args.model, None, focus="dialogue")
    print(json.dumps({"attempts": attempts, "decision": result}, ensure_ascii=False, indent=2))
    if len(attempts) != 2 or result.get("type") != "chat":
        parser.exit(1, "The model did not exercise the repeated-answer recovery; see the synthetic trace.\n")
    first = json.loads(attempts[0]["response"])
    if bridge._dialogue_text(first["text"]) != "365" or not any(
        word in result["text"].casefold() for word in ("obloha", "mrak", "hvězd", "nebe")
    ):
        parser.exit(1, "The expected baseline echo or recovered sky description was not observed.\n")


if __name__ == "__main__":
    asyncio.run(main())
