#!/usr/bin/env python3
"""Compare the same signed route before and after Planet Genesis, only on loopback."""
import argparse
import json
from pathlib import Path

from benchmark_genesis import cpu_stats
from benchmark_infinite import ROOT, git, real

BASELINE = "228c66ccb9aa93b47a6470e1f4c94954e7501fdd"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--pg-bin", required=True, type=Path)
    parser.add_argument("--pg-share", type=Path)
    args = parser.parse_args()
    base = args.baseline.resolve()
    if git(base, "rev-parse", "HEAD") != BASELINE or git(base, "status", "--porcelain"):
        parser.error("Use a clean worktree of " + BASELINE)
    before = real(base, "signed", args.pg_bin, args.pg_share)
    after = real(ROOT, "signed", args.pg_bin, args.pg_share)
    for k in ("movements", "last_position", "chunks_seen_by_both", "terrain_sha256"):
        assert before[k] == after[k], f"Terrain or workload changed on {k}"
    print(json.dumps({"environment": cpu_stats(), "baseline_revision": BASELINE,
                      "candidate_revision": git(ROOT, "rev-parse", "HEAD"),
                      "candidate_has_uncommitted_changes": bool(git(ROOT, "status", "--porcelain")),
                      "before": before, "after": after}, indent=2))


if __name__ == "__main__":
    main()
