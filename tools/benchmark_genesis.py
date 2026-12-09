#!/usr/bin/env python3
"""CPU-only benchmark: pure terrain, then optionally two isolated native servers.

    python tools/benchmark_genesis.py --baseline /path/to/clean-0.3.1-checkout
    # Add --pg-bin /usr/lib/postgresql/17/bin [--pg-share PATH] to run WS/DB.
Run from a virtualenv with backend/requirements.txt; no Docker, model or live
server is used. Linux /proc is required for process accounting.
"""
import argparse
import asyncio
from collections import deque
from contextlib import contextmanager, ExitStack, closing
from http.cookiejar import CookieJar
import json
import math
import os
from pathlib import Path
import platform
import resource
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler, Request


ROOT = Path(__file__).resolve().parents[1]
SEED = "genesis-benchmark-v1"


def quantiles(samples):
    ordered = sorted(samples)
    return {f"p{p}_ms": round(ordered[math.ceil(len(ordered) * p / 100) - 1] * 1000, 4)
            for p in (50, 95)}


def cpu_stats():
    return {
        "cpu": next((line.split(":", 1)[1].strip()
                     for line in Path("/proc/cpuinfo").read_text().splitlines()
                     if line.startswith("model name")), platform.processor()),
        "cpu_affinity": len(os.sched_getaffinity(0)),
        "memory_kib_visible": int(Path("/proc/meminfo").read_text().splitlines()[0].split()[1]),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "gpu_used": False,
    }


def pure(root, mode):
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root / "backend"))
    from world.map_data import load_world
    world = load_world(root / "shared/world.json")
    engine = None
    if mode != "baseline":
        from world.genesis import Genesis
        engine = Genesis(SEED)
        world = world.with_genesis(engine)

    started = time.process_time()
    samples = []
    peak = 0
    if mode == "explore":
        # Four region centres in a 3-entry cache induce deterministic evictions.
        # Alternate a cold chunk access with a hot access in each region.
        cold, warm = [], []
        for _ in range(500):
            for region in engine.regions:
                tick = time.perf_counter()
                engine.chunk_at(*region.center)
                cold.append(time.perf_counter() - tick)
                tick = time.perf_counter()
                engine.chunk_at(*region.center)
                warm.append(time.perf_counter() - tick)
                peak = max(peak, engine.cached_count)
        return {"mode": mode, "seed": SEED, "cold_reads": len(cold), "warm_reads": len(warm),
                "cold": quantiles(cold), "warm": quantiles(warm), "cache_peak": peak,
                "cpu_ms": round((time.process_time() - started) * 1000, 3),
                "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                "terrain_disk_bytes": 0}
    coords = [(x, y) for y in range(world.height) for x in range(world.width - 1)]
    count = 0
    for _ in range(500):
        tick = time.perf_counter()
        count += sum(world.passable(x, y) for x, y in coords)
        samples.append(time.perf_counter() - tick)
    return {"mode": mode, "tile_checks": len(coords) * 500, "passable_results": count,
            "sweep": quantiles(samples), "cache_peak": engine.cached_count if engine else 0,
            "cpu_ms": round((time.process_time() - started) * 1000, 3),
            "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "terrain_disk_bytes": 0}


def free_port():
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def process(args, log, *, cwd=None, env=None):
    with log.open("w+") as output, subprocess.Popen(args, cwd=cwd, env=env,
                                                     stdout=output, stderr=output) as child:
        try:
            yield child
        except BaseException:
            output.flush()
            print(log.read_text()[-5000:], file=sys.stderr)
            raise
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(10)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


def ready(child, check):
    for _ in range(150):
        if child.poll() is not None:
            raise RuntimeError(f"Child exited during startup: {child.returncode}")
        try:
            check()
            return
        except OSError:
            time.sleep(.1)
    raise RuntimeError("Service did not become ready")


def usage(pid):
    parent = Path(f"/proc/{pid}")
    fields = (parent / "stat").read_text().rsplit(")", 1)[1].split()
    rss = next(line for line in (parent / "status").read_text().splitlines()
               if line.startswith("VmHWM:"))
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK"), int(rss.split()[1])


def one_route(rows, pos, destination, bounds=30):
    todo = deque([pos])
    parents = {pos: None}
    while todo:
        here = todo.popleft()
        if here == destination:
            break
        for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1)):
            x, y = here[0] + dx, here[1] + dy
            if ((x, y) not in parents and 0 <= x < bounds and 0 <= y < len(rows)
                    and rows[y][x] in ".="):
                parents[x, y] = here
                todo.append((x, y))
    if destination not in parents:
        raise RuntimeError("Benchmark route is disconnected")
    route = []
    while destination != pos:
        prior = parents[destination]
        route.append((destination[0] - prior[0], destination[1] - prior[1]))
        destination = prior
    return route[::-1]


async def websocket_workload(port, explore):
    import websockets
    origin = f"http://127.0.0.1:{port}"
    ws = f"ws://127.0.0.1:{port}/ws"

    async def receive(client, packet_type):
        while True:
            result = json.loads(await asyncio.wait_for(client.recv(), 3))
            if result["type"] == "error":
                raise RuntimeError(result)
            if result["type"] == packet_type:
                return result

    def registered_header(index):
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

    first_cookie, second_cookie = (registered_header(i) for i in range(2))
    async with websockets.connect(ws, origin=origin, proxy=None, additional_headers=first_cookie) as left, \
            websockets.connect(ws, origin=origin, proxy=None, additional_headers=second_cookie) as right:
        for i, peer in enumerate((left, right)):
            await peer.send(json.dumps({"type": "join",
                                        **({"genesis": True} if explore else {})}))
            welcome = await receive(peer, "welcome")
            if i == 0:
                first = welcome
        await receive(left, "players")  # second join
        base = first["world"]
        spawn = (base["spawn"]["x"], base["spawn"]["y"])
        if explore:
            from world.genesis import GATE_Y, WIDTH
            route = one_route(base["tiles"], spawn, (29, GATE_Y)) + [(1, 0)] * (WIDTH - 31 - 1)
        else:
            leg = one_route(base["tiles"], spawn, (13, 10))
            route = (leg + [(-x, -y) for x, y in leg[::-1]]) * 4
        latencies = []
        here = spawn
        for dx, dy in route:
            tick = time.perf_counter()
            await left.send(json.dumps({"type": "move", "dx": dx, "dy": dy}))
            here = here[0] + dx, here[1] + dy
            for client in (left, right):
                message = await receive(client, "players")
                player = next(p for p in message["players"] if p["id"] == first["selfId"])
                if (player["x"], player["y"]) != here:
                    raise RuntimeError("Server returned inconsistent coordinates")
            latencies.append(time.perf_counter() - tick)
            await asyncio.sleep(.14)
    return {"movements": len(route), "last_position": list(here), "move_ack": quantiles(latencies)}


def real(root, mode, pg_bin, pg_share):
    import psycopg
    with tempfile.TemporaryDirectory(prefix="xlop-bench-") as directory, ExitStack() as stack:
        tmp = Path(directory)
        data = tmp / "pg"
        pg_port = free_port()
        password = secrets.token_hex(24)
        password_file = tmp / "pg-password"
        password_file.touch(mode=0o600)
        password_file.write_text(password + "\n")
        pg = [str(pg_bin / "initdb"), "-D", str(data), "-U", "xlop_bench", "--no-locale",
              "-E", "UTF8", "-A", "scram-sha-256", f"--pwfile={password_file}", "--no-sync"]
        if pg_share:
            pg.extend(["-L", str(pg_share)])
        subprocess.run(pg, check=True, stdout=subprocess.DEVNULL)
        password_file.unlink()
        postmaster = stack.enter_context(process(
            [str(pg_bin / "postgres"), "-D", str(data), "-h", "127.0.0.1", "-p", str(pg_port),
             "-c", "unix_socket_directories=",
             "-c", "shared_buffers=16MB"], tmp / "pg.log"
        ))
        dsn = f"postgresql://xlop_bench:{password}@127.0.0.1:{pg_port}/postgres"
        port = free_port()
        env = os.environ | {"DATABASE_URL": dsn, "ALLOWED_ORIGINS": f"http://127.0.0.1:{port}",
                            "COOKIE_SECURE": "0", "PYTHONPATH": str(root / "backend"),
                            "PYTHONDONTWRITEBYTECODE": "1", "WORLD_GENESIS_SEED": SEED}
        for variable in ("WORLD_PATH", "XLOP_ADMIN_PROFILE_IDS", "XLOP_DIRECTOR_ACTOR_ID", "XLOP_MAYOR_ACTOR_ID"):
            env.pop(variable, None)

        # Authenticate only to the fresh temporary cluster on its random loopback port.
        def check_pg():
            try:
                psycopg.connect(dsn, connect_timeout=1).close()
            except psycopg.OperationalError as error:
                raise OSError("Temporary PostgreSQL is starting") from error

        ready(postmaster, check_pg)
        api = stack.enter_context(process(
            [sys.executable, "-m", "uvicorn", "world.app:app", "--host", "127.0.0.1", "--port", str(port),
             "--no-access-log", "--ws", "websockets"], tmp / "api.log", cwd=root, env=env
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

        before = disk()
        cpu_start, _ = usage(api.pid)
        tick = time.monotonic()
        if mode == "explore":
            sys.path.insert(0, str(root / "backend"))
        workload = asyncio.run(websocket_workload(port, mode == "explore"))
        elapsed = time.monotonic() - tick
        cpu_end, rss = usage(api.pid)
        used = cpu_end - cpu_start
        return {"mode": mode, **workload, "elapsed_s": round(elapsed, 3),
                "api_cpu_s": round(used, 3), "api_cpu_one_core_pct": round(100 * used / elapsed, 3),
                "api_peak_rss_kib": rss, "database_before_bytes": before,
                "database_after_bytes": disk()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True, help="Local clean v0.3.1 baseline checkout")
    parser.add_argument("--pg-bin", type=Path, help="Optional PostgreSQL 17 executables for real WebSocket/DB")
    parser.add_argument("--pg-share", type=Path, help="PostgreSQL share dir, only for a relocated install")
    parser.add_argument("--pure-child", choices=("baseline", "village", "explore"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.baseline = args.baseline.resolve()
    cases = ((args.baseline, "baseline"), (ROOT, "village"), (ROOT, "explore"))
    if args.pure_child:
        root = args.baseline if args.pure_child == "baseline" else ROOT
        print(json.dumps(pure(root, args.pure_child)))
        return
    results = {"environment": cpu_stats(), "baseline_revision": subprocess.check_output(
        ["git", "-C", str(args.baseline), "rev-parse", "HEAD"], text=True).strip()}
    results["generator"] = [json.loads(subprocess.check_output(
        [sys.executable, __file__, "--baseline", str(args.baseline), "--pure-child", mode]))
        for _, mode in cases]
    if args.pg_bin:
        results["websocket_postgres"] = [real(root, mode, args.pg_bin.resolve(), args.pg_share)
                                         for root, mode in cases]
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
