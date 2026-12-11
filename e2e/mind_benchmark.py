"""Same unaided route with and without Mind, measuring a disposable Linux API."""
import json
import os
from pathlib import Path
import statistics
import time
from urllib.parse import urlsplit

import psycopg

from mind_acceptance import mind_bridge
from test_imagination import persona
from test_isolation import safe_origin
from test_life import AUTONOMY, result, task
from test_profiles_ai import BASE

TABLES = ("xlop_life_state", "xlop_life_chronicle", "xlop_mind_state")


def usage(pid):
    fields = Path(f"/proc/{pid}/stat").read_text().split(") ", 1)[1].split()
    rss = next(row for row in Path(f"/proc/{pid}/status").read_text().splitlines() if row.startswith("VmHWM:"))
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK"), int(rss.split()[1])


def db_usage(conn):
    writes = conn.execute("""
        SELECT relname,n_tup_ins+n_tup_upd+n_tup_del AS writes FROM pg_stat_user_tables
        WHERE relname=ANY(%s) ORDER BY relname
        """, (list(TABLES),)).fetchall()
    size, = conn.execute("SELECT pg_database_size(current_database())").fetchone()
    return dict(writes), size


def main():
    safe_origin(BASE)
    dsn = os.environ["XLOP_MIND_TEST_DSN"]
    if os.environ.get("XLOP_EMPTY_MIND_FIXTURE") != "1" or urlsplit(dsn).hostname != "127.0.0.1":
        raise RuntimeError("The benchmark is restricted to a disposable localhost database")
    pid = int(os.environ["XLOP_MIND_TEST_API_PID"])
    enabled = os.environ["XLOP_MIND_BENCH_MODE"] == "1"
    owner, _, actor, lease = persona("Gemma měření")
    owner.success("PUT", AUTONOMY, {"enabled": True})
    with psycopg.connect(dsn, autocommit=True) as db, mind_bridge(lease) as socket:
        before, disk_before = db_usage(db)
        cpu, _ = usage(pid)
        start = time.monotonic()
        offer = task(socket, "goal")
        assert ("mind" in offer["context"]) is enabled
        assert any(c["id"] == "north_path" for c in offer["context"]["choices"])
        spawn = db.execute("SELECT x,y FROM xlop_life_state WHERE actor_id=%s", (actor,)).fetchone()
        assert spawn == (14, 15)
        path, stamps = [spawn], [time.monotonic()]
        assert result(socket, offer, {"type": "goal", "goal_id": "north_path"}) == "applied"
        for _ in range(650):
            row = db.execute("SELECT x,y,goal FROM xlop_life_state WHERE actor_id=%s", (actor,)).fetchone()
            if row:
                x, y, goal = row
                if not path or path[-1] != (x, y):
                    path.append((x, y))
                    stamps.append(time.monotonic())
                if (x, y) == (15, 8) and goal is None:
                    break
            time.sleep(.1)
        else:
            raise RuntimeError("Controlled route did not finish")
        assert path[0] == (14, 15) and path[-1] == (15, 8) and len(path) >= 8, path
        duration = time.monotonic()-start
        cpu_after, rss = usage(pid)
        time.sleep(1.0)  # let the synthetic API's committed SQL counters settle
        after, disk_after = db_usage(db)
        delays = sorted((b - a) * 1000 for a, b in zip(stamps, stamps[1:]))
        print(json.dumps({"enabled": enabled, "path": path, "offered_model_turns_used": 1,
                          "seconds_to_arrival": round(duration, 3), "move_spacing_ms_p50": round(statistics.median(delays), 1),
                          "move_spacing_ms_p95_nearest_rank": round(delays[-1], 1),
                          "api_cpu_s": round(cpu_after-cpu, 3), "api_peak_rss_kib": rss,
                          "db_before_bytes": disk_before, "db_growth_bytes": disk_after-disk_before,
                          "rows_written": {t: after.get(t, 0)-before.get(t, 0) for t in TABLES}}, indent=2))


if __name__ == "__main__":
    main()
