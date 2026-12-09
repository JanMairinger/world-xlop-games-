# Civilization foundations (0.6.0, phase B)

Review this draft against the **Infinite Genesis** branch (#17), not against 0.5.0. It is a continuation of issue #16; do not merge or deploy either PR as a side effect of testing.

A registered explorer entering a discovered version-3 region can establish its reproducible settlement. The plan is stored once, separately from terrain and regional DNA. Footpaths and structures are overlays; they cannot change generation, block movement, or change any earlier tile. Guests can see a settlement but cannot create or change its objects. The region's current visible objects are shared with players in that region; an inventory is sent only to its own player. Inspect names in the panel. Pick up an item from the same or a cardinally adjacent tile, or drop an owned item on the current tile in a settlement. Inventory counts are stacks in the UI; individual entries have stable IDs and retain them through pickup and drop.

The server checks session, position, settlement, capacity and object kinds, locks the profile and destination settlement in PostgreSQL, and commits state and its journal event together. A retried successful request UUID never performs the operation twice. Concurrent attempts to collect one item yield at most one owner. A profile holds 12 individual items; a settlement can show up to 24 loose items. No model is called from movement or inventory. No trading, crafting, construction by AI, arbitrary object spawning or updates to the existing world are included.

## Isolated test and rollback

Use the isolated Compose setup in [INFINITE-0.6.0.md](INFINITE-0.6.0.md), a new Compose project and disposable credentials and database. Do not copy production data or use its host, volumes or tokens. On a signed-in account walk through a gateway, find a settlement, collect an object, drop it, and reload; a second browser should see the ground state but not the other account's inventory. Carry out a dump and restore in a different disposable database before considering an upgrade. Run the normal backend, client, Compose and upgrade pipelines; the PostgreSQL regressions must run against the disposable PostgreSQL 17 instance and must not be skipped.

The migration adds only `xlop_civ_settlement`, `xlop_civ_object` `xlop_civ_event` and `xlop_civ_budget`. Do not drop them during a binary rollback to phase A: Phase A ignores these tables and retained rows return when starting Phase B again. An offline restore from a pre-B dump removes settlements, objects and journal events recorded afterwards; back up new state first. Rollback further to 0.5 also follows the signed-position behavior documented in the Phase A guide. No existing profile, token, lore, location, DNA, discovery or history is rewritten by the migration.

Release gates after this first slice: isolated real-browser test and before/after CPU and database growth measurements on comparable hardware; UI/browser and actual test status are recorded in the PR. A per-world cap of 250,000 successful pickup/drop events stops new object writes rather than deleting history or silently dropping idempotency receipts; before long-running public use, prepare an archival policy.

## Verified locally on disposable infrastructure

- 138 backend tests passed on PostgreSQL 17.12; one optional test was skipped.
- Actual `pg_dump` / `pg_restore` preserved settlement, object ownership, inventory, journal and budget. Starting the Phase A binary against the restored database and returning to Phase B preserved those rows and the held item.
- The separate synthetic 0.5.0 upgrade/rollback fixture still preserves Lumiflora, profile, pairing, position, memories and history.
- Local CPU-only evidence is not a benchmark for HP. GitHub CI and target-hardware performance remain separate gates.

## Browser evidence

- [Desktop inventory](civilization/inventory-desktop.png): real browser on a disposable Nginx/Uvicorn/PostgreSQL stack.
- [360 px touch inventory](civilization/inventory-touch-fixture.png): browser contract fixture, not a production screenshot.
