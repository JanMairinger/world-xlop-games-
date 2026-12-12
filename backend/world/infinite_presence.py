"""Bounded stream and admission for the signed, opt-in expansion."""
import asyncio
from collections import deque
import logging
from time import monotonic

LOG = logging.getLogger(__name__)
MAX_PENDING = 2


class InfinitePresence:
    def __init__(self, state, hub):
        self.state, self.hub, self.engine = state, hub, hub.world.infinite
        self.pending = {}
        self.outline = {}
        self.loaded = False
        self.retry_after = {}
        self.full = False
        self.server_admissions = deque()
        self.actor_admissions: dict[str, deque[float]] = {}

    async def close(self):
        tasks = tuple(self.pending.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.state.close()

    async def initial_overview(self):
        if not self.loaded:
            self.outline.update({row["id"]: row | {"version": 3} for row in await self.state.discovered()})
            self.loaded = True

    def request(self, region, actor_id, now):
        """Only an actual, rate-limited adjacent move can request new terrain."""
        if region.id in self.pending:
            return "preparing"
        if self.full:
            return "limit"
        if len(self.pending) >= MAX_PENDING or self.retry_after.get(region.id, 0) > monotonic():
            return "busy"
        for actor, history in tuple(self.actor_admissions.items()):
            while history and now-history[0] >= 60:
                history.popleft()
            if not history:
                del self.actor_admissions[actor]
        while self.server_admissions and now-self.server_admissions[0] >= 60:
            self.server_admissions.popleft()
        history = self.actor_admissions.get(actor_id)
        if len(self.server_admissions) >= 8 or (history is not None and len(history) >= 4):
            return "busy"
        self.server_admissions.append(now)
        self.actor_admissions.setdefault(actor_id, deque()).append(now)

        async def materialize():
            try:
                dna = await self.state.ensure(region)
                if dna is None:
                    self.retry_after[region.id] = monotonic() + 10
                    self.full = await self.state.at_capacity()
            except Exception:
                LOG.warning("Could not prepare an Infinite Genesis area.")
                self.retry_after[region.id] = monotonic() + 5
            finally:
                self.pending.pop(region.id, None)
        self.pending[region.id] = asyncio.create_task(materialize())
        return "preparing"

    async def arrived(self, actor, x, y, *, reconcile=False):
        region = self.engine.region_at(x, y)
        if region is None or actor.kind != "human":
            return
        before = self.engine.region_at(actor.x, actor.y)
        if reconcile or before != region or region.id not in self.outline:
            self.update(region, await self.state.record(region, actor.id, actor.kind))

    def update(self, region, data):
        if data.get("discovered"):
            packed = region.public() | data | {"version": 3, "discovered": True}
            before = self.outline.get(region.id)
            self.outline[region.id] = packed
            if before != packed:
                self.hub.frontier.send_overview()

    async def rename(self, player, data):
        region = self.engine.region_at(player.x, player.y)
        if region is None or region.id != data["region_id"]:
            return False
        result = await self.state.name(region, player.id, data["name"])
        if not result:
            return False
        self.update(region, result)
        for viewer in self.hub.connected.values():
            self.sync(viewer)
        return True

    def sync(self, peer):
        if not peer.infinite:
            return
        x, y = peer.player.x, peer.player.y
        home = self.engine.region_at(x, y)
        wanted = {}
        if home is not None:
            dream = getattr(self.engine,"dream",None)
            castle = dream and getattr(peer,"dream",False) and dream.inside(x,y)
            offsets = ([(a,b) for a in (-8,0,8) for b in (-8,0,8)] if castle else
                       [(0,0),(8,0),(-8,0),(0,8),(0,-8)])
            for dx,dy in offsets:
                cx,cy = x+dx,y+dy
                nearby = self.engine.region_at(cx,cy)
                if (nearby is None or
                    (not dream.inside(cx,cy) if castle else nearby != home)):
                    continue
                chunk = self.engine.chunk_at(cx, cy)
                if chunk is not None:
                    info = self.outline.get(nearby.id, {})
                    overlay = {"discovered": bool(info)} | ({"name": info["name"]} if "name" in info else {})
                    wanted[chunk.id] = chunk.public() | overlay
        for key, packet in wanted.items():
            if peer.infinite_chunks.get(key) != packet:
                peer.send({"type": "region", "region": packet})
        peer.infinite_chunks = wanted
