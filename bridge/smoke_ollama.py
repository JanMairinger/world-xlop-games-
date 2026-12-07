#!/usr/bin/env python3
"""Exercise real local inference; no world connection, pairing, writes, or model download."""
import argparse
import asyncio
import sys

from xlop_bridge import BridgeError, Diagnostics, origin, propose

BASE_CONTEXT = {
    "world": "Gemma Village", "name": "Gemma", "personality": "Průvodkyně po vesnici.",
    "x": 4, "y": 2, "exits": [{"dx": 0, "dy": 1}],
}


async def smoke(model_url, model, rounds):
    diagnostics = Diagnostics(verbose=True)
    successes = 0
    for _ in range(rounds):
        for expected in ("move", "chat"):
            action = await propose(BASE_CONTEXT, "ollama", model_url, model, None,
                                   diagnostics, focus=expected)
            ok = action["type"] == expected
            print(f"smoke expected={expected} actual={action['type']} match={'yes' if ok else 'no'}",
                  flush=True)
            successes += ok
    diagnostics.report()
    print(f"smoke {successes}/{rounds * 2}")
    return 0 if successes == rounds * 2 else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-url", default="http://127.0.0.1:11434")
    parser.add_argument("--model", default="gemma3:1b")
    parser.add_argument("--rounds", type=int, choices=range(1, 21), default=3, metavar="1..20")
    args = parser.parse_args()
    try:
        return asyncio.run(smoke(origin(args.model_url, provider=True), args.model, args.rounds))
    except BridgeError as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
