# Autonomous building prototype (0.7.0)

This prototype is **off by default**. First run it in an isolated test world. Use a disposable stored profile, pair a local Bridge using Gemma 3 1B, and discover a version-3 frontier settlement while signed in. In the **test** Compose environment, set `WORLD_AUTOBUILD_ACTOR_ID` to that companion's UUID (the ID returned by its owner-only `GET /api/v1/companion`; never a lease token). Restart the test API and enable autonomy for that companion in its profile. No player needs to be connected after that.

At a normal autonomous turn, the eligible companion may choose a house, a well, or to rest. No chat or player command triggers construction. The server chooses a legal plot next to a path in an already discovered signed-frontier settlement, rechecks consent, presence, terrain, roads, landmarks, other structures and objects, then stores one real inspectable map overlay and a factual chronicle entry. This prototype does not depict Gemma travelling to the job site or harvesting materials: she chooses a project for an existing settlement, while the server places it. It does not create settlements, consume inventory, alter collisions, or rewrite terrain or legacy data. It shares the existing autonomy inference budget.

One configured actor per world, at most one attempt per 30 minutes per world (including refusals/timeouts), one addition per settlement, and at most 12 additions per world. Disabling companion autonomy or removing the server opt-in stops new attempts; committed buildings remain. Pausing an in-flight turn prevents the write. Older Bridges supporting v3 goal choices can participate; the current local Bridge uses a construction-specific prompt.

## Verification and rollback

Use the [isolated staging guide](INFINITE-0.6.0.md). Set `XLOP_TEST_DATABASE_URL` to an isolated PostgreSQL 17 endpoint and run `PYTHONPATH=backend python -m pytest -q backend`. The construction regression uses a real paired WebSocket, no connected players, and checks restart persistence and opt-out before commit. The Bridge tests run with `PYTHONPATH=bridge python -m unittest discover -s bridge/tests -v`.

Two additive tables hold constructions/chronicle evidence and the cooldown. Binary rollback to 0.6 hides these additions; do not remove the tables, so starting 0.7 again restores the overlays and history. Restoring a pre-prototype backup discards constructions and other writes made later. No automatic release or live rollout is included.

For the opt-in end-to-end model smoke, start CPU-only Ollama with `gemma3:1b` on loopback port 58129, then set `XLOP_TEST_CONSTRUCTION_GEMMA=1 PYTHONPATH=backend:bridge` and run the construction test above. The real model's choice travels back across the paired WebSocket, is stored in disposable PostgreSQL, and is verified after restart.
