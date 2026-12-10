# Civilization ideas (0.6.0, phase B2)

Stacked on civilization foundations (#18). In a signed frontier region with a settlement, open **Kniha světa**, choose your paired AI, then **Nápad na osadu** or **Nápad na předmět**. Requests reuse the existing lore queue and require current authorization, an online compatible Bridge, and the world-scoped position stored by the server. Use **Obnovit záznamy** after generation. The World Book is publicly readable: the proposal is labeled as pending fiction until a configured reviewer approves or rejects it. Approval does not build, rename, spawn, award, move, or delete anything.

Only three bounded values describe the location to the model: proposal kind, biome, and settlement size. No inventory, chat history, coordinates, profile identity, area name, or arbitrary instructions are passed to inference. The existing lore schema limits output to a title and short text; the server resolves and stores the eligible region itself. No inference runs merely by moving or discovering a region. Requests use the existing bounded queue, cooldowns and world-book limits. Older Bridges continue to work for their existing features; this action requires the optional v3 capability `xlop.civilization-ideas.v1`. Reconnect the updated Bridge without re-pairing when its existing lease is valid.

## Isolated verification and downgrade

- Backend with disposable PostgreSQL 17: `PYTHONPATH=backend python -m pytest -q backend` (set `XLOP_TEST_DATABASE_URL` to an isolated database).
- Bridge tests: `PYTHONPATH=bridge python -m unittest discover -s bridge/tests -v`.
- Client: `npm ci && npm run build` inside `client/`. From the repository root run `WORLD_URL=http://127.0.0.1:4173 python client/tests/civilization_ideas_ui.py` against a disposable Compose or preview service.
- Follow the [Phase B isolation and backup procedure](CIVILIZATION-0.6.0.md). The only new table is `xlop_civ_idea`, linking a lore row to an existing settlement. Preserve it in backups and during a binary rollback. Earlier servers do not expose its proposal category or region, but still render the associated entry as ordinary reviewed or pending fiction. Returning to Phase B2 restores the association. A pre-B2 database restore removes newer proposals as well as other post-backup writes.

No crafting, trading, autonomous construction, or production deployment is included.
