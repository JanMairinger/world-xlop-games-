#!/usr/bin/env python3
"""Exercise real local inference; no world connection, pairing, writes, or model download."""
import argparse
import asyncio
import sys

from xlop_bridge import BridgeError, Diagnostics, OllamaModel, origin, propose

BASE_CONTEXT = {
    "world": "Gemma Village", "name": "Gemma", "personality": "Průvodkyně po vesnici.",
    "x": 4, "y": 2, "exits": [{"dx": 0, "dy": 1}],
}


async def smoke(model_url, model, rounds, *, rich=False, autonomous=False):
    diagnostics = Diagnostics(verbose=True)
    successes = 0
    cases = [("move", BASE_CONTEXT, "move"), ("chat", BASE_CONTEXT, "chat")]
    if rich or autonomous:
        basic = {key: BASE_CONTEXT[key] for key in ("world", "name", "personality")}
        dialogue = basic | {"history": [
            {"role": "human", "text": "Naše výprava míří do Lyrie."},
            {"role": "ai", "text": "Cíl výpravy už známe."},
            {"role": "human", "text": "Kam jsme chtěli putovat? Řekni jen název."},
        ]}
        lore = basic | {"category": "legend", "topic": "krome"}
        cases.extend([("dialogue", dialogue, "chat"), ("lore", lore, "lore")])
    if autonomous:
        choices = basic | {"choices": [{"id": "well", "label": "Prozkoumat studnu"},
                                       {"id": "rest", "label": "Odpočinout si"}]}
        landmark_lore = lore | {"landmark": "Břeh rybníka"}
        cases = [("dialogue", dialogue, "chat"), ("goal", choices, "goal"),
                 ("lore", landmark_lore, "lore")]
    for _ in range(rounds):
        for focus, context, expected in cases:
            action = await propose(context, "ollama", model_url, model, None,
                                   diagnostics, focus=focus)
            ok = action["type"] == expected
            if focus == "dialogue":
                ok = ok and "lyri" in action["text"].casefold()
            print(f"smoke turn={focus} expected={expected} actual={action['type']} match={'yes' if ok else 'no'}",
                  flush=True)
            successes += ok
    total = rounds * len(cases)
    diagnostics.report()
    print(f"smoke {successes}/{total}")
    return 0 if successes == total else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-url", default="http://127.0.0.1:11434")
    parser.add_argument("--model", default="gemma3:1b")
    parser.add_argument("--ollama-thinking", choices=("default", "off"), default="default")
    parser.add_argument("--rounds", type=int, choices=range(1, 21), default=3, metavar="1..20")
    parser.add_argument("--rich", action="store_true", help="zkus i kontextovou repliku a fikci (v2)")
    parser.add_argument("--autonomous", action="store_true", help="zkus v3 výběr cíle, odpověď a legendu")
    args = parser.parse_args()
    try:
        model = OllamaModel(args.model, disable_thinking=True) if args.ollama_thinking == "off" else args.model
        return asyncio.run(smoke(origin(args.model_url, provider=True), model, args.rounds,
                                 rich=args.rich, autonomous=args.autonomous))
    except BridgeError as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
