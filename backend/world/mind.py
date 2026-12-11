"""Small server-owned need simulation. No model/timer, contact, or world mutation."""
from dataclasses import dataclass, replace
from math import isfinite

FEATURE = "xlop.mind.v1"
FIELDS = ("curiosity", "creativity", "social", "safety", "fatigue")
UNIT = 60_000  # 1 point = 60,000 units; integer units preserve fractional minutes.
MAX_SCORE = 100 * UNIT
MAX_ACTIVE_MS = 60_000
MAX_SITES = 32
MAX_EVENTS = 32
KEEP = ...
EVENTS = frozenset({"move", "visit", "blocked", "rest", "legend", "build", "dialogue"})


@dataclass(frozen=True)
class Event:
    kind: str
    key: str
    site: str | None = None


@dataclass(frozen=True)
class Mind:
    units: tuple = tuple(x * UNIT for x in (50, 35, 25, 20, 10))
    seen: tuple = ()
    events: tuple = ()
    last: str | None = None
    rest_until: float = 0
    rest_remaining: int = 0
    legend_cycle: str | None = None
    saved_at: str | None = None
    recovering: bool = False

    def scores(self):
        return dict(zip(FIELDS, ((n + UNIT // 2) // UNIT for n in self.units)))

    def context(self):
        return {"scores": self.scores(), "last": self.last}


def elapsed_ms(previous, current):
    if (previous is None or not isfinite(previous) or not isfinite(current) or current <= previous):
        return 0
    return int(min(current - previous, MAX_ACTIVE_MS / 1000) * 1000)


def evolve(mind, active_ms, wall, *, event=None, rest_until=KEEP, legend_cycle=KEEP, recovering=KEEP):
    """Time is online, bounded and supplied from the live monotonic clock only."""
    dt = min(MAX_ACTIVE_MS, max(0, active_ms))
    if event is not None:
        if event.kind not in EVENTS or not 1 <= len(event.key) <= 80:
            raise ValueError("Invalid internal mind event")
        if event.key in mind.events:
            return mind
        if event.kind == "visit" and (not isinstance(event.site, str) or not 1 <= len(event.site) <= 32):
            raise ValueError("Invalid visited site")
    rest = int(max(0, min(dt, mind.rest_remaining, (mind.rest_until - wall) * 1000 + dt))) if (
        mind.rest_until > 0 and isfinite(wall)) else 0
    c, r, s, q, f = mind.units
    c, r, s, q, f = c + 2 * dt, r + dt, s + dt, q - 4 * dt, f - 24 * rest
    seen, keys, last = mind.seen, mind.events, mind.last
    if event is not None:
        keys, last = (*keys, event.key)[-MAX_EVENTS:], event.kind
        if event.kind == "move":
            f += 2 * UNIT
        elif event.kind == "visit":
            c -= (2 if event.site in seen else 16) * UNIT
            seen = (*[site for site in seen if site != event.site], event.site)[-MAX_SITES:]
            f += UNIT
        elif event.kind == "blocked":
            q += 8 * UNIT
        elif event.kind in {"legend", "build"}:
            r -= (18 if event.kind == "legend" else 24) * UNIT
            f += (2 if event.kind == "legend" else 3) * UNIT
        elif event.kind == "dialogue":
            s -= 14 * UNIT
    return replace(mind, units=tuple(min(MAX_SCORE, max(0, n)) for n in (c, r, s, q, f)),
                   seen=seen, events=keys, last=last,
                   rest_until=mind.rest_until if rest_until is KEEP else rest_until,
                   rest_remaining=mind.rest_remaining - rest if rest_until is KEEP else
                       int(max(0, min(45_000, (rest_until - wall) * 1000))),
                   legend_cycle=mind.legend_cycle if legend_cycle is KEEP else legend_cycle,
                   recovering=mind.recovering if recovering is KEEP else recovering)


class MindStore:
    async def initialize(self, conn):
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS xlop_mind_state (
                world_id uuid NOT NULL REFERENCES xlop_instance_identity(namespace_id),
                actor_id uuid NOT NULL REFERENCES xlop_companion(id) ON DELETE CASCADE,
                version integer NOT NULL DEFAULT 1 CHECK (version = 1),
                units integer[] NOT NULL CHECK (cardinality(units)=5 AND array_position(units,NULL) IS NULL
                    AND 0 <= ALL(units) AND 6000000 >= ALL(units)),
                seen text[] NOT NULL CHECK (cardinality(seen)<=32),
                events text[] NOT NULL CHECK (cardinality(events)<=32),
                last text CHECK (last IN ('move','visit','blocked','rest','legend','build','dialogue')),
                rest_until double precision NOT NULL DEFAULT 0,
                recovering boolean NOT NULL DEFAULT false,
                rest_remaining integer NOT NULL DEFAULT 0 CHECK (rest_remaining BETWEEN 0 AND 45000),
                legend_cycle uuid,
                saved_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (world_id, actor_id)
            )
        """)
        await conn.execute("""
            ALTER TABLE xlop_mind_state ADD COLUMN IF NOT EXISTS recovering boolean NOT NULL DEFAULT false
        """)

    @staticmethod
    def _keys(actor):
        return actor["worldId"], actor["id"]

    async def read(self, conn, actor, *, lock=False):
        result = await conn.execute("""
            SELECT units,seen,events,last,rest_until,rest_remaining,legend_cycle,saved_at,recovering
            FROM xlop_mind_state WHERE world_id=%s AND actor_id=%s
        """ + (" FOR UPDATE" if lock else ""), self._keys(actor))
        row = await result.fetchone()
        if row is None:
            return None
        units, seen, events, last, rest_until, remaining, cycle, stamp, recovering = row
        return Mind(tuple(units), tuple(seen), tuple(events), last, rest_until, remaining,
                    str(cycle) if cycle else None, stamp.isoformat(), recovering)

    async def update(self, conn, actor, active_ms, wall, **changes):
        old = await self.read(conn, actor, lock=True)
        if old is None:
            # SELECT FOR UPDATE cannot lock a missing row. Unique keys serialize
            # competing initialization; read the actual winner before applying.
            await conn.execute("""
                INSERT INTO xlop_mind_state (world_id,actor_id,units,seen,events)
                VALUES (%s,%s,%s,ARRAY[]::text[],ARRAY[]::text[]) ON CONFLICT DO NOTHING
            """, (*self._keys(actor), list(Mind().units)))
            old = await self.read(conn, actor, lock=True)
        if old is None:
            raise RuntimeError("Cannot initialize companion mind")
        row = evolve(old, active_ms, wall, **changes)
        if row == old:
            return old
        stamp, = await (await conn.execute("""
            UPDATE xlop_mind_state SET units=%s,seen=%s,events=%s,last=%s,rest_until=%s,rest_remaining=%s,
                legend_cycle=%s,recovering=%s,saved_at=clock_timestamp()
            WHERE world_id=%s AND actor_id=%s RETURNING saved_at
        """, (list(row.units), list(row.seen), list(row.events), row.last, row.rest_until,
              row.rest_remaining, row.legend_cycle, row.recovering, *self._keys(actor)))).fetchone()
        return replace(row, saved_at=stamp.isoformat())
