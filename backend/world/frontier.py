"""One authoritative stream of discovered geography and local frontier chunks."""
import asyncio
import logging

LOG = logging.getLogger(__name__)


class Frontier:
    def __init__(self, engine, state, hub):
        self.engine = engine
        self.state = state
        self.hub = hub
        self.pending = {}
        self.metadata = {}
        self.outline = {}
        self.loaded = False

    async def close(self):
        tasks = tuple(self.pending.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def request(self, region):
        if region is None or self.engine.dna(region) is not None or region.id in self.pending:
            return
        from time import monotonic
        if getattr(self, "retry_at", 0) > monotonic():
            return

        async def materialize():
            try:
                await self.state.ensure(region)
            except Exception:
                # The DB failure is logged without model output or user data.
                self.retry_at = monotonic() + 2.0
                LOG.warning("Could not prepare an Evolution region.")
            finally:
                self.pending.pop(region.id, None)
        self.pending[region.id] = asyncio.create_task(materialize())

    def warm(self, x, y):
        if 59 <= x < 64 and abs(y - 11) <= 3:
            self.request(self.engine.region_at(64, 11))
        if x >= 64:
            # At most the current leaf and cardinal neighbors within two tiles.
            for px, py in ((x, y), (x+2, y), (x-2, y), (x, y+2), (x, y-2)):
                self.request(self.engine.region_at(px, py))

    async def initial_overview(self):
        if self.loaded:
            return
        self.outline = {r["id"]: r | {"version": 2} for r in await self.state.discovered()}
        self.metadata.update({k: {field: value for field, value in r.items()
                                  if field in {"name", "discovered", "biome", "suggestedName"}}
                              for k, r in self.outline.items()})
        for region in self.hub.world.genesis.regions:
            if region.id not in self.hub.region_metadata:
                self.hub.region_metadata[region.id] = await self.hub.genesis_state.read(region.id)
        self.loaded = True

    def send_overview(self, peer=None):
        village = self.hub.world
        regions = [{"id": village.id, "x": 0, "y": 0, "width": village.width,
                    "height": village.height, "name": village.data["name"],
                    "discovered": True}]
        for region in village.genesis.regions:
            data = self.hub.region_metadata.get(region.id, {})
            if data.get("discovered"):
                regions.append(region.public() | data | {"version": 1})
        regions.extend(self.outline.values())
        packet = {"type": "overview", "regions": regions}
        extension = getattr(self.hub, "infinite", None)
        expanded = {"type": "overview", "regions": [*regions, *extension.outline.values()]} if extension else packet
        for target in [peer] if peer else self.hub.connected.values():
            if target.evolution:
                target.send(expanded if target.infinite else packet)

    def sync(self, peer):
        if not peer.evolution or peer.player is None:
            return
        centers = [peer.player]
        following = self.hub.companions.get(peer.followed)
        if following and following.player:
            centers.append(following.player)
        wanted = {}
        for player in centers:
            region = self.engine.region_at(player.x, player.y)
            if region is None:
                continue
            for dx, dy in ((0, 0), (8, 0), (-8, 0), (0, 8), (0, -8)):
                x, y = player.x+dx, player.y+dy
                if self.engine.region_at(x, y) != region:
                    continue
                chunk = self.engine.chunk_at(x, y)
                if chunk is not None:
                    wanted[chunk.id] = chunk.public() | self.metadata.get(region.id, {"discovered": False})
        for key, packet in wanted.items():
            previous = peer.evolution_chunks.get(key)
            if previous != packet:
                peer.send({"type": "region", "region": packet})
        peer.evolution_chunks = wanted

    def sync_actor(self, actor_id: str):
        peer = self.hub.connected.get(actor_id)
        if peer:
            self.sync(peer)
        for peer in self.hub.connected.values():
            if peer.followed == actor_id:
                self.sync(peer)

    async def arrive(self, actor, x, y, *, reconcile=False):
        self.warm(x, y)
        region = self.engine.region_at(x, y)
        if region is None:
            return
        before = self.engine.region_at(actor.x, actor.y)
        if (actor.kind in {"human", "ai"} and
                (reconcile or before != region or region.id not in self.metadata)):
            data = await self.state.record(region, actor.id, actor.kind)
            self._set(region, data)

    def _set(self, region, data):
        previous = self.metadata.get(region.id)
        self.metadata[region.id] = data
        if data.get("discovered"):
            self.outline[region.id] = region.public() | data | {"version": 2}
            if previous != data:
                self.send_overview()

    async def rename(self, peer, data):
        player = peer.player
        region = self.engine.region_at(player.x, player.y)
        if region is None or data["region_id"] != region.id:
            return False
        result = await self.state.name(region, player.id, data["name"])
        if not result:
            return False
        self._set(region, result)
        for target in self.hub.connected.values():
            self.sync(target)
        return True

    async def propose(self, player, kind, value):
        region = self.engine.region_at(player.x, player.y)
        if region is None:
            return False
        if not await self.state.propose(region, player.id, kind, value):
            return False
        self._set(region, await self.state.read(region))
        for target in self.hub.connected.values():
            self.sync(target)
        return True
