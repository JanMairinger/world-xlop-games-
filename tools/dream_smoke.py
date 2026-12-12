"""Run one isolated local authoring call; no game, DB, model download or commit.

Run from repository root with an already installed model:
    python tools/dream_smoke.py --seed moon-garden > /tmp/echo-blueprint.json
Blueprint is emitted only after validation; metrics are printed to stderr.
"""
import argparse
import asyncio
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from world.dream_blueprint import DreamAuthorError, MODEL, author_with_metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:11434")
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--seed", required=True, help="Opaque public creative seed; no private data")
    parser.add_argument("--castle", action="store_true", help="Ask the model for a validated modular castle kit, too.")
    args = parser.parse_args()
    try:
        plan, metrics = asyncio.run(author_with_metrics(args.url, args.seed, args.model, castle=args.castle))
    except (ValueError, DreamAuthorError) as error:
        parser.exit(1, f"Dream Engine: {error}\n")
    print(json.dumps(metrics, ensure_ascii=False), file=sys.stderr)
    print(json.dumps(plan, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
