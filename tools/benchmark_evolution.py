#!/usr/bin/env python3
"""Measure Evolution relative to the exact 0.4.0 baseline.

  python tools/benchmark_evolution.py --baseline ../world-0.4 --pg-bin /usr/lib/postgresql/17/bin

The optional PostgreSQL/WebSocket cases create fresh password-only clusters and
bind them and the API to random loopback ports. No containers, GPU, external
service, or credentials from the environment are used. Linux /proc is used for
API resource accounting. Install backend requirements first for socket cases.
"""
import argparse
import asyncio
from contextlib import ExitStack
from hashlib import sha256
from http.cookiejar import CookieJar
import json
import os
import resource
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler, Request

from benchmark_genesis import cpu_stats, free_port, one_route, process, quantiles, ready, usage

ROOT = Path(__file__).resolve().parents[1]
BASELINE_SHA = "569769d9b29977fa062d388632e376e74a7c29d7"
SEED = "evolution-benchmark-v1"
NAMESPACE = "523f1063-d04d-4c30-990b-004534e60f34"
EXTENSION_SEED = sha256(f"{NAMESPACE}:{SEED}".encode()).hexdigest()


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def committed_evolution(seed=SEED):
    sys.path.insert(0, str(ROOT / "backend"))
    from world.evolution import Evolution

    world = Evolution(seed)
    dna_times = []
    for region in world.regions:
        tick = time.perf_counter()
        world.commit(region, world.prepare(region, None))
        dna_times.append(time.perf_counter() - tick)
    if world.cached_count != 0:
        raise RuntimeError("Preparing offline DNA unexpectedly generated a chunk")
    return world, dna_times


def pure_evolution():
    world, dna_times = committed_evolution(EXTENSION_SEED)
    from world.evolution import ORIGIN_X, WIDTH, HEIGHT, CHUNK_SIZE, DEFAULT_CACHE_SIZE

    points = [(x, y) for y in range(0, HEIGHT, CHUNK_SIZE) for x in range(ORIGIN_X, WIDTH, CHUNK_SIZE)]
    cold, warm = [], []
    peak = 0
    start = time.process_time()
    for _ in range(16):
        for coords in points:
            tick = time.perf_counter()
            if world.chunk_at(*coords) is None:
                raise RuntimeError("Committed chunk missing")
            cold.append(time.perf_counter() - tick)
            tick = time.perf_counter()
            world.chunk_at(*coords)
            warm.append(time.perf_counter() - tick)
            peak = max(peak, world.cached_count)
    if peak != DEFAULT_CACHE_SIZE:
        raise RuntimeError("Evolution cache is not bounded as configured")
    return {"mode": "0.5.0-v2", "seed": SEED, "logical_regions": len(world.regions),
            "unique_chunks": len(points), "fallback_prepare_commit": quantiles(dna_times),
            "cold_reads": len(cold), "warm_reads": len(warm),
            "cold": quantiles(cold), "warm": quantiles(warm), "cache_peak": peak,
            "cpu_ms": round((time.process_time() - start) * 1000, 3),
            "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "terrain_disk_bytes": 0}


def extension_route(seed=SEED):
    world, _ = committed_evolution(seed)
    from world.evolution import ORIGIN_X, WIDTH, HEIGHT, CHUNK_SIZE, GATEWAY
    rows = [["#"] * WIDTH for _ in range(HEIGHT)]
    for y in range(0, HEIGHT, CHUNK_SIZE):
        for x in range(ORIGIN_X, WIDTH, CHUNK_SIZE):
            tilemap = world.chunk_at(x, y)
            for i, row in enumerate(tilemap.tiles):
                rows[y + i][x:x + CHUNK_SIZE] = row
    destination = WIDTH - CHUNK_SIZE // 2, HEIGHT - CHUNK_SIZE // 2
    return one_route(rows, GATEWAY, destination, bounds=WIDTH)


async def websocket_workload(port, extended_path, sample_usage):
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
                if result["type"] == "region":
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
                                        **({"evolution": True} if extended_path else {})}))
            welcome = await receive(peer, i, "welcome")
            players.append(welcome["selfId"])
            if i == 0:
                first = welcome
        await receive(left, 0, "players")  # second join
        base = first["world"]
        spawn = (base["spawn"]["x"], base["spawn"]["y"])
        path = one_route(base["tiles"], spawn, (29, 11)) + [(1, 0)] * 33  # finish x62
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
                    packet = await receive(peers[sender], sender, "players", preparing_ok=bool(extended_path))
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

        for dx, dy in path:
            here = here[0] + dx, here[1] + dy
            await move(dx, dy, here)
        v1_count = len(latencies)
        if extended_path:
            here = (64, 11)
            await move(1, 0, here)
            for dx, dy in extended_path:
                here = here[0] + dx, here[1] + dy
                await move(dx, dy, here)

        elapsed = time.monotonic() - start
        cpu_after, rss = sample_usage()
        api_cpu = cpu_after - cpu_before
    if chunks[0] != chunks[1]:
        raise RuntimeError("Clients disagree about the generated terrain")
    v1 = sorted((key, terrain) for key, terrain in chunks[0].items() if key[0] < 64)
    v2_count = len(chunks[0]) - len(v1)
    if len(v1) != 4 or (extended_path and v2_count < 2):
        raise RuntimeError("Both clients must see all v1 regions and an extended walk must cross v2 regions")
    return {"movements": len(latencies), "moves_per_player": len(latencies) // 2,
            "region_preparing_retries": prepares, "last_position": list(here),
            "move_ack": quantiles(latencies), "v1_move_ack": quantiles(latencies[:v1_count]),
            **({"v2_move_ack": quantiles(latencies[v1_count:])} if extended_path else {}),
            "regions_seen_by_both": len(chunks[0]), "evolution_regions_seen_by_both": v2_count,
            "v1_terrain_sha256": sha256(json.dumps(v1, separators=(",", ":")).encode()).hexdigest(),
            "elapsed_s": round(elapsed, 3), "api_cpu_s": round(api_cpu, 3),
            "api_cpu_one_core_pct": round(100 * api_cpu / elapsed, 3),
            "api_peak_rss_kib": rss}


def usage_pg(pid):
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return sum(int(fields[i]) for i in (11, 12, 13, 14)) / os.sysconf("SC_CLK_TCK")


def real(root, mode, pg_bin, pg_share):
    import psycopg
    from psycopg.types.json import Jsonb

    with tempfile.TemporaryDirectory(prefix="xlop-evo-bench-") as directory, ExitStack() as stack:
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

        path = extension_route(EXTENSION_SEED) if mode == "evolution" else None
        before, pg_cpu_before = disk(), usage_pg(pg.pid)
        stats = asyncio.run(websocket_workload(port, path, lambda: usage(api.pid)))
        pg_cpu = usage_pg(pg.pid) - pg_cpu_before
        after = disk()
        return {"mode": mode, **stats, "postgres_version": pg_version,
                "postgres_cpu_reaped_children_s_including_registration": round(pg_cpu, 3),
                "database_before_bytes": before, "database_after_bytes": after,
                "database_growth_bytes": after - before}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True, help="Clean exact 0.4.0 worktree")
    parser.add_argument("--pg-bin", type=Path, help="PostgreSQL 17 bin dir for real WebSocket/DB")
    parser.add_argument("--pg-share", type=Path, help="Share dir, for a relocated install")
    parser.add_argument("--skip-kernel", action="store_true", help="Run only selected WebSocket cases")
    parser.add_argument("--kernel-child", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--real-case", choices=("baseline-v1", "candidate-v1", "evolution"),
                        action="append", help="Run selected cases, default all three")
    args = parser.parse_args()
    if args.kernel_child:
        print(json.dumps(pure_evolution()))
        return
    base = args.baseline.resolve()
    sha = git(base, "rev-parse", "HEAD")
    if sha != BASELINE_SHA or git(base, "status", "--porcelain"):
        parser.error(f"Baseline must be a clean checkout of {BASELINE_SHA}")
    results = {"environment": cpu_stats(), "baseline_revision": sha,
               "candidate_revision": git(ROOT, "rev-parse", "HEAD"),
               "candidate_has_uncommitted_changes": bool(git(ROOT, "status", "--porcelain")),
               "seed": SEED, "disposable_namespace": NAMESPACE}
    if not args.skip_kernel:
        probes = []
        for worktree, label in ((base, "0.4.0-v1"), (ROOT, "0.5.0-v1")):
            result = json.loads(subprocess.check_output(
                [sys.executable, str(worktree / "tools/benchmark_genesis.py"),
                 "--baseline", str(base), "--pure-child", "explore"]))
            result["mode"] = label
            probes.append(result)
        probes.append(json.loads(subprocess.check_output(
            [sys.executable, __file__, "--baseline", str(base), "--kernel-child"])))
        results["generator"] = probes
    if args.pg_bin:
        cases = args.real_case or ("baseline-v1", "candidate-v1", "evolution")
        results["websocket_postgres"] = [real(base if mode == "baseline-v1" else ROOT, mode,
                                             args.pg_bin.resolve(), args.pg_share) for mode in cases]
        if len({item["v1_terrain_sha256"] for item in results["websocket_postgres"]}) != 1:
            raise RuntimeError("Baseline and candidate v1 terrain differs for the same seed")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
