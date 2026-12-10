#!/usr/bin/env python3
"""Compare Infinite Genesis with a pinned 0.5.0 checkout on Linux/CPU.

  python tools/benchmark_infinite.py --baseline ../world-0.5 \
      --pg-bin /usr/lib/postgresql/17/bin

The optional end-to-end benchmark uses real authenticated WebSockets and a
disposable PostgreSQL 17 database per case. Only loopback ports are opened.
No Ollama, production data, browser rendering, Docker or external tools run.
"""
import argparse
import asyncio
from collections import deque
from contextlib import ExitStack
from hashlib import sha256
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import resource
import secrets
import subprocess
import sys
import tempfile
import time
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler, Request

from benchmark_evolution import (
    EXTENSION_SEED, NAMESPACE, SEED, extension_route, git, usage_pg,
)
from benchmark_genesis import cpu_stats, free_port, one_route, process, quantiles, ready, usage

ROOT = Path(__file__).resolve().parents[1]
BASELINE_SHA = "c81dc1ba19c80ac1e3dc3b90ccc6734e130becb7"


def engine():
    sys.path.insert(0, str(ROOT / "backend"))
    from world.infinite import Infinite
    return Infinite(EXTENSION_SEED)


def signed_route():
    world = engine()
    from world.infinite import CHUNK_SIZE, REGION_SIZE
    walkable = set()
    for rx, ry in ((-32, -64), (0, -64), (-32, -32), (0, -32)):
        region = world.region_at(rx, ry)
        world.commit(region, world.prepare(region, None))
        for y in range(ry, ry + REGION_SIZE, CHUNK_SIZE):
            for x in range(rx, rx + REGION_SIZE, CHUNK_SIZE):
                for v, row in enumerate(world.chunk_at(x, y).tiles):
                    walkable.update((x + u, y + v) for u, tile in enumerate(row) if tile in ".=")
    origin, target = (14, -1), (-12, -44)
    parents, queue = {origin: None}, deque([origin])
    steps = ((1, 0), (0, -1), (-1, 0), (0, 1))
    while queue and target not in parents:
        x, y = queue.popleft()
        for dx, dy in steps:
            p = x + dx, y + dy
            if p in walkable and p not in parents:
                parents[p] = (x, y)
                queue.append(p)
    route = []
    while target != origin:
        prev = parents[target]
        route.append((target[0] - prev[0], target[1] - prev[1]))
        target = prev
    return route[::-1]


def pure_infinite():
    world = engine()
    from world.infinite import CHUNK_SIZE, DEFAULT_CACHE_SIZE, REGION_SIZE
    # Fixed workload: 4 signed territories, 64 chunks, 16 passes (cold + warm).
    points, ready_times = [], []
    for rx, ry in ((-32, -64), (0, -64), (-32, -32), (0, -32)):
        tick = time.perf_counter()
        region = world.region_at(rx, ry)
        world.commit(region, world.prepare(region, None))
        ready_times.append(time.perf_counter() - tick)
        points.extend((x, y) for y in range(ry, ry + REGION_SIZE, CHUNK_SIZE)
                      for x in range(rx, rx + REGION_SIZE, CHUNK_SIZE))
    if world.cached_count != 0:
        raise RuntimeError("DNA-only admission warmed the terrain cache")
    cold, warm, peak = [], [], 0
    start = time.process_time()
    for _ in range(16):
        for point in points:
            tick = time.perf_counter()
            chunk = world.chunk_at(*point)
            cold.append(time.perf_counter() - tick)
            if chunk is None:
                raise RuntimeError("Expected committed terrain")
            tick = time.perf_counter()
            world.chunk_at(*point)
            warm.append(time.perf_counter() - tick)
            peak = max(peak, world.cached_count)
    if peak != DEFAULT_CACHE_SIZE:
        raise RuntimeError("Infinite Genesis cache exceeded or failed to reach its configured cap")
    return {"mode": "0.6.0-v3", "radius": 2, "committed_territories": world.committed_count,
            "unique_chunks": len(points), "fallback_prepare_commit": quantiles(ready_times),
            "cold_reads": len(cold), "warm_reads": len(warm),
            "cold": quantiles(cold), "warm": quantiles(warm), "cache_peak": peak,
            "cpu_ms": round((time.process_time() - start) * 1000, 3),
            "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "terrain_disk_bytes": 0}


async def websocket_workload(port, path, signed, sample_usage):
    import websockets

    origin = f"http://127.0.0.1:{port}"
    ws = f"ws://127.0.0.1:{port}/ws"

    def register(index):
        jar = CookieJar()
        client = build_opener(ProxyHandler({}), HTTPCookieProcessor(jar))
        request = Request(origin + "/api/v1/auth/register", method="POST",
                          headers={"Origin": origin, "Content-Type": "application/json"},
                          data=json.dumps({"username": f"benchmark_{index}", "nickname": f"Benchmark {index}",
                                           "password": secrets.token_hex(18)}).encode())
        with client.open(request, timeout=5) as response:
            json.load(response)
        socket_request = Request(origin + "/ws")
        jar.add_cookie_header(socket_request)
        return {"Cookie": socket_request.get_header("Cookie")}

    chunks = [{}, {}]

    async def receive(client, index, packet_type, *, preparing_ok=False):
        async with asyncio.timeout(5):
            while True:
                result = json.loads(await client.recv())
                if result["type"] == "error":
                    if preparing_ok and result["code"] == "region_preparing":
                        return result
                    raise RuntimeError(result)
                if result["type"] == "region" and (not signed or result["region"].get("version") == 3):
                    item = result["region"]
                    key = (item["x"], item["y"], item["width"], item["height"])
                    terrain = item["id"], tuple(item["tiles"])
                    if chunks[index].setdefault(key, terrain) != terrain:
                        raise RuntimeError("Terrain changed during the benchmark")
                if result["type"] == packet_type:
                    return result

    left_cookie, right_cookie = (register(i) for i in range(2))
    async with websockets.connect(ws, origin=origin, proxy=None, additional_headers=left_cookie) as left, \
            websockets.connect(ws, origin=origin, proxy=None, additional_headers=right_cookie) as right:
        peers = (left, right)
        players = []
        for i, peer in enumerate(peers):
            await peer.send(json.dumps({"type": "join", "genesis": True,
                                        "evolution": True, **({"infinite": True} if signed else {})}))
            welcome = await receive(peer, i, "welcome")
            players.append(welcome["selfId"])
            if i == 0:
                first = welcome
        await receive(left, 0, "players")  # second join
        base = first["world"]
        spawn = (base["spawn"]["x"], base["spawn"]["y"])
        if signed and base.get("infinite", {}).get("minY", 0) >= 0:
            raise RuntimeError("Server did not negotiate signed coordinates")
        if signed:
            approach = one_route(base["tiles"], spawn, (14, 1))
            threshold, entrance = (0, -1), (14, -1)
        else:
            approach = one_route(base["tiles"], spawn, (29, 11)) + [(1, 0)] * 33
            threshold, entrance = (1, 0), (64, 11)
        here, latencies = spawn, []
        cpu_before, _ = sample_usage()
        start = time.monotonic()

        prepares = 0

        async def move(dx, dy, expected):
            nonlocal prepares
            for sender, receiver in ((0, 1), (1, 0)):
                tick = time.perf_counter()
                for _ in range(10):
                    await peers[sender].send(json.dumps({"type": "move", "dx": dx, "dy": dy}))
                    packet = await receive(peers[sender], sender, "players", preparing_ok=True)
                    if packet["type"] == "players":
                        break
                    prepares += 1
                    await asyncio.sleep(.14)
                else:
                    raise RuntimeError("Fallback DNA did not materialize within the retry budget")
                observer = await receive(peers[receiver], receiver, "players")
                for state in (packet, observer):
                    player = next(p for p in state["players"] if p["id"] == players[sender])
                    if (player["x"], player["y"]) != expected:
                        raise RuntimeError(f"Expected {expected}, server returned {player['x'], player['y']}")
                latencies.append(time.perf_counter() - tick)
            await asyncio.sleep(.14)  # 125 ms server movement budget, independent of host speed

        for dx, dy in approach:
            here = here[0] + dx, here[1] + dy
            await move(dx, dy, here)
        core_count = len(latencies)
        here = entrance
        await move(*threshold, here)
        for dx, dy in path:
            here = here[0] + dx, here[1] + dy
            await move(dx, dy, here)

        elapsed = time.monotonic() - start
        cpu_after, rss = sample_usage()
        api_cpu = cpu_after - cpu_before
    if chunks[0] != chunks[1]:
        raise RuntimeError("Clients disagree about the generated terrain")
    if len(chunks[0]) < 4 or here != ((-12, -44) if signed else (124, 60)):
        raise RuntimeError("Exploration did not traverse the expected route")
    return {"movements": len(latencies), "moves_per_player": len(latencies) // 2,
            "region_preparing_retries": prepares, "last_position": list(here),
            "move_ack": quantiles(latencies), "core_move_ack": quantiles(latencies[:core_count]),
            "frontier_move_ack": quantiles(latencies[core_count:]),
            "chunks_seen_by_both": len(chunks[0]),
            "terrain_sha256": sha256(json.dumps(sorted(chunks[0].items()),
                                                      separators=(",", ":")).encode()).hexdigest(),
            "elapsed_s": round(elapsed, 3), "api_cpu_s": round(api_cpu, 3),
            "api_cpu_one_core_pct": round(100 * api_cpu / elapsed, 3),
            "api_peak_rss_kib": rss}


def real(root, mode, pg_bin, pg_share):
    import psycopg
    from psycopg.types.json import Jsonb

    with tempfile.TemporaryDirectory(prefix="xlop-infinite-bench-") as directory, ExitStack() as stack:
        tmp = Path(directory)
        data = tmp / "pg"
        pg_port = free_port()
        password = secrets.token_hex(24)
        password_file = tmp / "pg-password"
        password_file.touch(mode=0o600)
        password_file.write_text(password + "\n")
        init = [str(pg_bin / "initdb"), "-D", str(data), "-U", "xlop_bench", "--no-locale",
                "-E", "UTF8", "-A", "scram-sha-256", f"--pwfile={password_file}", "--no-sync"]
        if pg_share:
            init += ["-L", str(pg_share)]
        subprocess.run(init, check=True, stdout=subprocess.DEVNULL)
        password_file.unlink()
        pg = stack.enter_context(process(
            [str(pg_bin / "postgres"), "-D", str(data), "-h", "127.0.0.1", "-p", str(pg_port),
             "-c", "unix_socket_directories=", "-c", "shared_buffers=16MB"], tmp / "pg.log"
        ))
        dsn = f"postgresql://xlop_bench:{password}@127.0.0.1:{pg_port}/postgres"

        def check_pg():
            try:
                psycopg.connect(dsn, connect_timeout=1).close()
            except psycopg.OperationalError as error:
                raise OSError("Temporary PostgreSQL is starting") from error

        ready(pg, check_pg)
        # Pin the disposable world namespace as well as the seed so the
        # exact frontier route and workload are reproducible across runs.
        with psycopg.connect(dsn) as db:
            db.execute("""
                CREATE TABLE xlop_world (
                    id text PRIMARY KEY, definition jsonb NOT NULL,
                    created_at timestamptz NOT NULL DEFAULT now())
                """)
            db.execute("""
                CREATE TABLE xlop_instance_identity (
                    map_id text PRIMARY KEY REFERENCES xlop_world(id),
                    namespace_id uuid NOT NULL UNIQUE,
                    created_at timestamptz NOT NULL DEFAULT now())
                """)
            definition = json.loads((root / "shared/world.json").read_text())
            db.execute("INSERT INTO xlop_world (id, definition) VALUES (%s, %s)",
                       (definition["id"], Jsonb(definition)))
            db.execute("INSERT INTO xlop_instance_identity (map_id, namespace_id) VALUES (%s, %s)",
                       (definition["id"], NAMESPACE))
        pg_version = subprocess.check_output([str(pg_bin / "postgres"), "--version"], text=True).strip()
        port = free_port()
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(("WORLD_", "XLOP_", "PG", "OLLAMA_", "UVICORN_"))}
        env.update(DATABASE_URL=dsn, ALLOWED_ORIGINS=f"http://127.0.0.1:{port}", COOKIE_SECURE="0",
                   PYTHONPATH=str(root / "backend"), PYTHONDONTWRITEBYTECODE="1",
                   WORLD_GENESIS_SEED=SEED)
        api = stack.enter_context(process(
            [sys.executable, "-m", "uvicorn", "world.app:app", "--host", "127.0.0.1", "--port", str(port),
             "--no-access-log", "--ws", "websockets", "--ws-per-message-deflate", "false"],
            tmp / "api.log", cwd=root, env=env
        ))
        opener = build_opener(ProxyHandler({}))

        def check_api():
            with opener.open(f"http://127.0.0.1:{port}/health", timeout=1) as response:
                if json.load(response)["status"] != "ok":
                    raise OSError("API is starting")

        ready(api, check_api)

        def disk():
            with psycopg.connect(dsn) as db:
                return db.execute("SELECT pg_database_size(current_database())").fetchone()[0]

        signed = mode == "signed"
        path = signed_route() if signed else extension_route(EXTENSION_SEED)
        before, pg_cpu_before = disk(), usage_pg(pg.pid)
        stats = asyncio.run(websocket_workload(port, path, signed, lambda: usage(api.pid)))
        pg_cpu = usage_pg(pg.pid) - pg_cpu_before
        after = disk()
        return {"mode": mode, **stats, "postgres_version": pg_version,
                "postgres_cpu_reaped_children_s_including_registration": round(pg_cpu, 3),
                "database_before_bytes": before, "database_after_bytes": after,
                "database_growth_bytes": after - before}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True, help="Clean exact 0.5.0 worktree")
    parser.add_argument("--pg-bin", type=Path, help="PostgreSQL 17 bin dir, to include real WS/DB")
    parser.add_argument("--pg-share", type=Path, help="Share dir, for a relocated PostgreSQL install")
    parser.add_argument("--case", action="append", choices=("baseline-v2", "candidate-v2", "signed"))
    parser.add_argument("--kernel-child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    base = args.baseline.resolve()
    sha = git(base, "rev-parse", "HEAD")
    if sha != BASELINE_SHA or git(base, "status", "--porcelain"):
        parser.error(f"Baseline must be a clean checkout of {BASELINE_SHA}")
    if args.kernel_child:
        print(json.dumps(pure_infinite()))
        return
    results = {"environment": cpu_stats(), "baseline_revision": sha,
               "candidate_revision": git(ROOT, "rev-parse", "HEAD"),
               "candidate_has_uncommitted_changes": bool(git(ROOT, "status", "--porcelain")),
               "seed": SEED, "disposable_namespace": NAMESPACE}
    probes = []
    for checkout, label in ((base, "0.5.0-v2"), (ROOT, "0.6.0-v2")):
        val = subprocess.check_output(
            [sys.executable, "-c", "import json;from benchmark_evolution import pure_evolution;"
             "print(json.dumps(pure_evolution()))"], cwd=checkout / "tools"
        )
        probes.append(json.loads(val) | {"mode": label})
    probes.append(json.loads(subprocess.check_output(
        [sys.executable, __file__, "--baseline", str(base), "--kernel-child"])))
    results["generator"] = probes
    if args.pg_bin:
        pg_bin = args.pg_bin.resolve()
        runs = []
        for mode in args.case or ("baseline-v2", "candidate-v2", "signed"):
            checkout = base if mode == "baseline-v2" else ROOT
            runs.append(real(checkout, mode, pg_bin, args.pg_share))
        if len({r["terrain_sha256"] for r in runs if r["mode"] != "signed"}) > 1:
            raise RuntimeError("Legacy v1/v2 terrain disagrees across versions")
        results["websocket_postgres"] = runs
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
