# Inspect buildings (0.6.0, phase B3)

In an established frontier settlement, open the panel under the map, find **Stavby**, and stand on or one cardinal step from a building. Use **Prohlédnout** to read the description of a house, well, market or ruin. Guests can inspect too; this is a read-only action, not an item transfer. The description clears when the player walks out of range.

Building IDs are derived from the world, region, persisted settlement version, plot and building type. Server reads the existing settlement only, then checks the authoritative live tile, region, requested ID and distance. Each session is limited to five inspections per ten seconds. No database rows, terrain, inventories, transactions or AI state change. Older clients ignore the optional building identifiers. With an older server, the new client sees no inspect buttons. There is no migration or separate rollback step.

Test in the [isolated Phase B environment](CIVILIZATION-0.6.0.md). Backend tests with a disposable PostgreSQL 17 database verify scope, position, request validation, stable IDs and rate limiting. The real browser scenario crosses the northern gateway, picks up and drops an object, then approaches and inspects a house. The desktop and touch browser fixture also covers a guest inspecting a well, an action becoming unavailable out of range, and existing inventory controls.
