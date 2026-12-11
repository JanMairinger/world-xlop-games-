#!/usr/bin/env python3
"""Offline verification/benchmark of Echo cube topology; no database or network.

    python tools/demo_echo_globe.py --mini 8 --steps 100000
"""
import argparse
import json
from pathlib import Path
import platform
import sys
import time
import tracemalloc

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from world.planet_topology import CubeSphere, Direction, ECHO, Face, Tile


def equator(edge):
    if not 2 <= edge <= 128:
        raise ValueError("The complete demo route is intentionally limited to a small globe")
    g = CubeSphere(edge)
    pos = start = Tile(Face.PX, 0, edge // 2)
    seen, order = set(), []
    for _ in range(g.equator_intervals):
        if pos in seen:
            raise RuntimeError("The miniature route revisited a tile too early")
        seen.add(pos)
        if not order or order[-1] != pos.face.value:
            order.append(pos.face.value)
        step = g.move(pos, Direction.E)
        if step.heading is not Direction.E:
            raise RuntimeError("The equatorial heading changed")
        pos = step.tile
    if pos != start:
        raise RuntimeError("Equatorial route failed to close")
    return {"edge": edge, "route": order, "steps": len(seen), "closed": True}


def sample_metrics():
    n = ECHO.edge
    points = sorted({0, n // 8, n // 4, n // 2, n - 1 - n // 4, n - 1 - n // 8, n - 1})
    lengths, areas = [], []
    for u in points:
        for v in points:
            e, a = ECHO.tile_metrics(Tile(Face.PX, u, v))
            lengths.extend(e)
            areas.append(a)
    return {"sample_n": len(areas),
            "edge_m_min_max": [round(min(lengths), 6), round(max(lengths), 6)],
            "area_m2_min_max": [round(min(areas), 6), round(max(areas), 6)]}


def advance(steps):
    # Starting two tiles before a seam guarantees crossing even with a short
    # run. Do not retain the route: memory use stays flat for any step count.
    at = Tile(Face.PX, ECHO.edge - 2, ECHO.edge // 2)
    heading = Direction.E
    for _ in range(steps):
        result = ECHO.move(at, heading)
        at, heading = result.tile, result.heading
    return ECHO.label(at)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mini", type=int, default=8)
    parser.add_argument("--steps", type=int, default=100_000)
    args = parser.parse_args()
    if not 2 <= args.mini <= 128 or not 1 <= args.steps <= 1_000_000:
        parser.error("Use --mini 2..128 and --steps 1..1000000")
    proof = equator(args.mini)
    start = time.perf_counter_ns()
    finish = advance(args.steps)
    ns = time.perf_counter_ns() - start
    tracemalloc.start()
    try:
        assert advance(args.steps) == finish
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    print(json.dumps({"runtime": platform.python_version(), "miniature": proof,
                      "echo": {"face_side": ECHO.edge, "equator_intervals": ECHO.equator_intervals,
                               "logical_cells": ECHO.cell_count, **sample_metrics()},
                      "benchmark": {"steps": args.steps, "µs_per_step": round(ns / args.steps / 1000, 3),
                                    "tracked_transient_bytes": peak, "last": finish,
                                    "tiles_generated": 0, "disk_writes": 0}}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
