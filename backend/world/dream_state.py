"""One immutable Dream per Echo installation, no DB lock during inference."""
import asyncio
from dataclasses import dataclass
from hashlib import sha256
import json
import logging
import os
import stat
import time

from psycopg.types.json import Jsonb

from .dream_blueprint import author_with_metrics, split_blueprint
from .dream_land import BITS, SLOTS, SIZE, candidates, compile_land, footprint

LOG = logging.getLogger("uvicorn.error.dream")
MAX_FILE = 16_384


@dataclass(frozen=True)
class DreamProgress:
    clues: int = 0
    opened: bool = False
    done: bool = False


def plain_file(path):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("Duplicate Dream Blueprint field")
        return obj
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise ValueError("Expected a regular readonly Blueprint file")
        data = f.read(MAX_FILE+1)
    if len(data)>MAX_FILE:
        raise ValueError("Blueprint file exceeds byte limit")
    return json.loads(data,object_pairs_hook=unique)


def raster_digest(land):
    return sha256("\n".join(land.tiles).encode("ascii")).hexdigest()


class DreamState:
    def __init__(self, infinity):
        self.infinity = infinity
        self.store, self.engine, self.world = infinity.store, infinity.engine, infinity.world_id
        self.land = None
        self.resolved = False
        self.combat_enabled = os.getenv("WORLD_DREAM_COMBAT") == "1"
        self.combat_engine = self.combat_enabled and os.getenv("WORLD_COMBAT_ENGINE") == "1"
        self.author_url = os.getenv("WORLD_DREAM_OLLAMA_URL","")
        self.hint_url = os.getenv("WORLD_DREAM_HINT_OLLAMA_URL","")
        self.model = "gemma4:e2b"
        self.worker = None
        self.hint_task = None
        self.last_hint = float("-inf")

    async def initialize(self):
        async with await self.store.connect() as conn:
            await conn.execute("SELECT pg_advisory_xact_lock(8104, 50)")
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_dream (
                    world_id uuid PRIMARY KEY REFERENCES xlop_genesis_config(world_id),
                    version integer NOT NULL CHECK (version=1),
                    x integer NOT NULL CHECK (x%32=0),
                    y integer NOT NULL CHECK (y%32=0),
                    seed char(64) NOT NULL,
                    source text NOT NULL CHECK (source IN ('ollama','operator_blueprint')),
                    blueprint jsonb NOT NULL,
                    raster_sha char(64) NOT NULL,
                    author_metrics jsonb NOT NULL DEFAULT '{}'::jsonb,
                    resolved boolean NOT NULL DEFAULT false,
                    created_at timestamptz NOT NULL DEFAULT now()
                )
            """)
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_dream_progress (
                    world_id uuid NOT NULL REFERENCES xlop_dream(world_id),
                    kind text NOT NULL CHECK (kind IN ('human','guest')),
                    actor_id uuid NOT NULL,
                    profile_id uuid GENERATED ALWAYS AS
                        (CASE WHEN kind='human' THEN actor_id ELSE NULL END) STORED
                        REFERENCES xlop_profile(id) ON DELETE CASCADE,
                    guest_id uuid GENERATED ALWAYS AS
                        (CASE WHEN kind='guest' THEN actor_id ELSE NULL END) STORED
                        REFERENCES xlop_guest(id) ON DELETE CASCADE,
                    clues smallint NOT NULL CHECK (clues BETWEEN 0 AND 7),
                    opened boolean NOT NULL CHECK (NOT opened OR clues=7),
                    done boolean NOT NULL CHECK (NOT done OR opened),
                    PRIMARY KEY (world_id,kind,actor_id)
                )
            """)
            if self.combat_enabled:
                await conn.execute("""
                    CREATE TABLE IF NOT EXISTS xlop_dream_combat (
                        world_id uuid NOT NULL,
                        kind text NOT NULL,
                        actor_id uuid NOT NULL,
                        defeated smallint NOT NULL CHECK (defeated BETWEEN 0 AND 1023),
                        claimed boolean NOT NULL CHECK (NOT claimed OR defeated=1023),
                        PRIMARY KEY (world_id,kind,actor_id),
                        FOREIGN KEY (world_id,kind,actor_id)
                            REFERENCES xlop_dream_progress(world_id,kind,actor_id) ON DELETE CASCADE
                    )
                """)
            row = await (await conn.execute("""
                SELECT x,y,seed,blueprint,raster_sha,resolved,author_metrics FROM xlop_dream WHERE world_id=%s
            """,(self.world,))).fetchone()
        if row:
            x,y,seed,plan,digest,self.resolved,metrics = row
            cells = footprint(self.engine,x,y)
            if not cells or any(self.engine.dna(r) is None for r in cells):
                raise RuntimeError("Published Dream has no valid committed footprint")
            land = compile_land(plan,x,y,seed,castle=metrics.get("castle"))
            if raster_digest(land) != digest:
                raise RuntimeError("Dream compiler version does not reproduce the saved raster")
            self.engine.install_dream(land)
            self.land = land

    async def publish(self, plan, seed, source, metrics=None):
        """Publication and four immutable cell admissions are one transaction."""
        admitted = []
        plan, design = split_blueprint(plan)
        evidence = dict(metrics or {})
        if design:
            evidence["castle"] = design
        else:
            evidence.pop("castle",None)
        async with await self.store.connect() as conn:
            await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 810406))",(self.world,))
            saved = await (await conn.execute("SELECT 1 FROM xlop_dream WHERE world_id=%s",(self.world,))).fetchone()
            if saved:
                return False
            committed = dict(await (await conn.execute("""
                SELECT region_id,true FROM xlop_infinite_region WHERE world_id=%s
            """,(self.world,))).fetchall())
            if len(committed)+4>self.infinity.region_cap:
                raise ValueError("Dream exceeds remaining Infinite region quota")
            for x,y in candidates(self.engine,seed):
                cells = footprint(self.engine,x,y)
                if not any(r.id in committed for r in cells):
                    break
            else:
                raise ValueError("Dream cannot overwrite committed terrain")
            land = compile_land(plan,x,y,seed,castle=design)
            await conn.execute("""
                INSERT INTO xlop_dream(world_id,version,x,y,seed,source,blueprint,raster_sha,author_metrics)
                VALUES (%s,1,%s,%s,%s,%s,%s,%s,%s)
            """,(self.world,x,y,seed,source,Jsonb(land.plan),raster_digest(land),Jsonb(evidence)))
            for r in cells:
                dna = dict(self.engine.prepare(r,None),biome=land.plan["biome"])
                await conn.execute("""
                    INSERT INTO xlop_infinite_region(world_id,region_id,x,y,version,dna,source,name)
                    VALUES (%s,%s,%s,%s,3,%s,'deterministic',%s)
                """,(self.world,r.id,r.x,r.y,Jsonb(dna),land.plan["title"]))
                admitted.append((r,dna))
        for r,dna in admitted:
            self.engine.commit(r,dna)
            self.infinity._known.add(r.id)
        self.engine.install_dream(land)
        self.land = land
        return True

    async def prepare_once(self, hub, *, filename=""):
        """One low-priority job per world. No player action starts a model."""
        if self.land or not (filename or self.author_url):
            return
        started = time.monotonic()
        metrics = {}
        try:
            # One session advisory lock. No transaction or terrain lock is
            # held during the model request; closing/cancelling releases it.
            async with await self.store.connect() as guard:
                await guard.commit()
                await guard.set_autocommit(True)
                locked, = await (await guard.execute("""
                    SELECT pg_try_advisory_lock(hashtextextended(%s::text, 810450))
                """,(self.world,))).fetchone()
                if not locked:
                    return
                saved = await (await guard.execute("SELECT 1 FROM xlop_dream WHERE world_id=%s",(self.world,))).fetchone()
                if saved:
                    return
                seed = sha256(f"Dream A1:{self.world}:{self.engine.seed}".encode()).hexdigest()
                # Skip expensive inference when the current save cannot
                # accommodate four untouched cells. Recheck under publish lock.
                if (len(self.infinity._known)+4>self.infinity.region_cap or
                    not any(all(self.engine.dna(r) is None for r in footprint(self.engine,x,y))
                            for x,y in candidates(self.engine,seed))):
                    LOG.info("Dream author deferred: no room within the current region budget")
                    return
                if filename:
                    plan = await asyncio.to_thread(plain_file,filename)
                    source = "operator_blueprint"
                else:
                    # Do not start background authoring against a busy local
                    # companion or an app-less shared model already serving.
                    if hub.companions or os.getenv("WORLD_DNA_OLLAMA_URL")==self.author_url:
                        LOG.info("Dream author deferred: local companions are active")
                        return
                    plan, metrics = await author_with_metrics(self.author_url,seed,self.model)
                    source = "ollama"
                    LOG.info("Dream author inference complete: seconds=%s tokens=%s",
                             metrics.get("wall_seconds"),metrics.get("eval_count"))
                author_finished = time.monotonic()
                async with hub.lock:
                    if await self.publish(plan,seed,source,metrics):
                        LOG.info("Dream A1 published four signed cells: prepare=%.3fs publish=%.3fs",
                                 author_finished-started,time.monotonic()-author_finished)
                        for peer in hub.connected.values():
                            if peer.dream:
                                peer.send(self.packet(peer))
        except (ValueError, RuntimeError, OSError, TimeoutError, RecursionError):
            LOG.warning("Dream remained unpublished: blueprint or placement not available")

    async def progress(self, player):
        if not self.land:
            return DreamProgress()
        async with await self.store.connect() as conn:
            row = await (await conn.execute("""
                SELECT clues,opened,done FROM xlop_dream_progress WHERE world_id=%s AND kind=%s AND actor_id=%s
            """,(self.world,player.kind,player.id))).fetchone()
        return DreamProgress(*row) if row else DreamProgress()

    async def save(self, player, progress):
        actor = self.infinity._actor_id(player.id,player.kind)
        async with await self.store.connect() as conn:
            if actor is None or not await self.infinity._locked_actor(conn,actor,player.kind):
                raise RuntimeError("Dream player is no longer available")
            row = await (await conn.execute("""
                INSERT INTO xlop_dream_progress(world_id,kind,actor_id,clues,opened,done)
                VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT(world_id,kind,actor_id) DO UPDATE SET
                    clues=xlop_dream_progress.clues|EXCLUDED.clues,
                    opened=xlop_dream_progress.opened OR EXCLUDED.opened,
                    done=xlop_dream_progress.done OR EXCLUDED.done
                RETURNING clues,opened,done
            """,(self.world,player.kind,actor,progress.clues,progress.opened,progress.done))).fetchone()
            if progress.done:
                await conn.execute("UPDATE xlop_dream SET resolved=true WHERE world_id=%s AND NOT resolved",(self.world,))
        if progress.done:
            self.resolved = True
        return DreamProgress(*row)

    async def combat_progress(self, player):
        async with await self.store.connect() as conn:
            return await (await conn.execute("""
                SELECT defeated,claimed FROM xlop_dream_combat
                WHERE world_id=%s AND kind=%s AND actor_id=%s
            """,(self.world,player.kind,player.id))).fetchone() or (0,False)

    async def save_combat(self, player, encounter):
        actor = self.infinity._actor_id(player.id,player.kind)
        async with await self.store.connect() as conn:
            if actor is None or not await self.infinity._locked_actor(conn,actor,player.kind):
                return False
            row = await (await conn.execute("""
                INSERT INTO xlop_dream_combat(world_id,kind,actor_id,defeated,claimed)
                SELECT world_id,kind,actor_id,%s,%s FROM xlop_dream_progress
                WHERE world_id=%s AND kind=%s AND actor_id=%s AND opened
                ON CONFLICT(world_id,kind,actor_id) DO UPDATE SET
                    defeated=xlop_dream_combat.defeated|EXCLUDED.defeated,
                    claimed=xlop_dream_combat.claimed OR EXCLUDED.claimed
                RETURNING defeated,claimed
            """,(encounter.defeated,encounter.claimed,self.world,player.kind,actor))).fetchone()
        return row == (encounter.defeated, encounter.claimed)

    def packet(self, peer, *, message=None):
        land, p, progress = self.land, peer.player, peer.dream_progress
        inside = land.inside(p.x,p.y)
        def xy(point):
            return {"x":point[0],"y":point[1]}
        sites = land.plan["sites"]
        result = {"type":"dream","title":land.plan["title"],"legend":land.plan["legend"],
                  "portal":{"x":13,"y":10},"inside":inside,"open":progress.opened,
                  "done":progress.done,"resolved":self.resolved,
                  "clues":[{"id":s["slot"],"rune":s["rune"],"line":s["actor"]["line"] +
                            " · Nápis: " + ("začátek","zlom","konec")[land.plan["order"].index(s["slot"])]}
                           for s in sites if progress.clues & BITS[s["slot"]]]}
        if inside:
            result.update(area=xy((land.x,land.y))|{"width":SIZE,"height":SIZE},
                          castle={"version":1,"style":land.style},
                          exit=xy(land.exit), door=xy(land.door)|{"name":land.plan["gate"]},
                          finale=xy(land.point(land.finale)),
                          sites=[{"id":s["slot"],"name":s["name"],"kind":s["kind"],
                                  "actor":{k:s["actor"][k] for k in ("name","kind")}}|xy(land.point(SLOTS[s["slot"]]))
                                 for s in sites])
        if message:
            result["message"] = message
        return result

    def hints(self, peer, level):
        land, p, prog = self.land, peer.player, peer.dream_progress
        if not land.inside(p.x,p.y):
            return ("Přijď k ceduli v Gemma Village (X 13 / Y 10) a otevři Snění.",)
        if prog.done:
            return ("Příběh je uzavřený. K návratu slouží stejná cesta k výstupu.",)
        missing = [s for s in land.plan["sites"] if not prog.clues & BITS[s["slot"]]]
        if missing:
            def distance(s):
                x,y = land.point(SLOTS[s["slot"]])
                return abs(p.x-x)+abs(p.y-y)
            site = min(missing,key=distance)
            x,y = land.point(SLOTS[site["slot"]])
            if level:
                return (f"Z tvé pozice je nejblíž místo {site['name']} (X {x} / Y {y}). Promluv tam s postavou {site['actor']['name']}.",
                        f"Hledej {site['actor']['name']} v místě {site['name']} (X {x} / Y {y}). Tam získáš další stopu.")
            direction = ("na západ" if x<p.x else "na východ") if abs(x-p.x)>abs(y-p.y) else (
                "na sever" if y<p.y else "na jih")
            return ((f"Nejbližší svědek je odsud {direction}. Hledej značku Snění.",
                     f"Vydej se {direction}; nejbližší neprozkoumané místo má svědka.") if distance(site)>1 else (
                    "Stojíš u svědka. Oslov ho akcí Snění.",))
        if prog.opened:
            x,y = land.point(land.finale)
            return (f"Brána je otevřená. Závěr tě čeká uvnitř na X {x} / Y {y}.",)
        x,y = land.door
        if level == 2:
            lookup = {s["slot"]:s["rune"] for s in land.plan["sites"]}
            return (f"U brány (X {x} / Y {y}) zadej: " + " → ".join(lookup[s] for s in land.plan["order"]) + ".",)
        if level == 1:
            return (f"Vrať se k bráně (X {x} / Y {y}). Pořadí najdeš v tom, co popisují svědci.",
                    f"Brána (X {x} / Y {y}) chce pořadí tří symbolů, ne pořadí tvé návštěvy.")
        return ("Nasbírané výroky porovnej. U brány je seřaď tak, jak se příběh odehrál.",
                "Všechny tři stopy už máš. K bráně se vrať s příběhem složeným v čase.")
