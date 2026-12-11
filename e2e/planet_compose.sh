#!/usr/bin/env bash
# Exact previous main, new runtime and rollback using disposable Compose data only.
set -Eeuo pipefail
umask 077
root=$(cd "$(dirname "$0")/.." && pwd)
baseline=$(cd "${1:?pass exact pinned baseline checkout}" && pwd)
test "$(git -C "$baseline" rev-parse HEAD)" = 228c66ccb9aa93b47a6470e1f4c94954e7501fdd
fixture=$(mktemp -d)
project="xlop-planet-ci-$(openssl rand -hex 6)"
printf 'WORLD_PORT=4197\nWORLD_GENESIS_SEED=fixture\nPOSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 24)" > "$fixture/env"
old() { docker compose -p "$project" --env-file "$fixture/env" -f "$baseline/compose.yaml" "$@"; }
new() { docker compose -p "$project" --env-file "$fixture/env" -f "$root/compose.yaml" "$@"; }
cleanup() {
  result=$?
  if [ "$result" != 0 ]; then new logs --no-color --tail 70 || true; fi
  new down --volumes --remove-orphans || true
  rm -r -- "$fixture"
  exit "$result"
}
trap cleanup EXIT
export XLOP_E2E_URL=http://127.0.0.1:4197
cd "$root"
phase() { python e2e/planet_transition.py "$1" "$fixture/state" "$fixture/tiles"; }
snapshot() (
  for table in xlop_profile xlop_imagination_memory xlop_imagination_lore xlop_life_chronicle xlop_infinite_region \
      xlop_infinite_position xlop_infinite_visit xlop_infinite_event xlop_civ_settlement \
      xlop_civ_object xlop_civ_construction; do
    new exec -T db psql -XAt -v ON_ERROR_STOP=1 -U xlop -d "$1" \
      -c "SELECT row_to_json(t)::text FROM $table AS t ORDER BY 1"
  done | sha256sum | cut -d' ' -f1
)
old build
old up -d --wait db
old run --rm --no-deps -T -e XLOP_EMPTY_BROWSER_FIXTURE=1 api python - < e2e/seed_browser_world.py
old up -d --wait
phase seed
old exec -T -e XLOP_EMPTY_BROWSER_FIXTURE=1 api python - < e2e/seed_planet_settlement.py
phase baseline
baseline_hash=$(snapshot xlop_world)
old exec -T db pg_dump -U xlop -Fc xlop_world > "$fixture/pre-planet.dump"
sha256sum "$fixture/pre-planet.dump" > "$fixture/pre-planet.sha256"
sha256sum -c "$fixture/pre-planet.sha256"
old exec -T db createdb -U xlop xlop_restore
old exec -T db pg_restore -U xlop --exit-on-error -d xlop_restore < "$fixture/pre-planet.dump"
test "$baseline_hash" = "$(snapshot xlop_restore)"
new up --build -d --wait
phase planet
test "$baseline_hash" = "$(snapshot xlop_world)"
new restart api
new up -d --wait
phase planet
test "$baseline_hash" = "$(snapshot xlop_world)"
old up --build -d --wait
phase baseline
test "$baseline_hash" = "$(snapshot xlop_world)"
new up --build -d --wait
phase planet
test "$baseline_hash" = "$(snapshot xlop_world)"
cat > "$fixture/restore.yaml" <<'YAML'
services:
  api:
    environment:
      DATABASE_URL: "postgresql://xlop:${POSTGRES_PASSWORD:?disposable fixture password required}@db:5432/xlop_restore"
YAML
restored() { docker compose -p "$project" --env-file "$fixture/env" -f "$root/compose.yaml" -f "$fixture/restore.yaml" "$@"; }
restored up -d --wait
phase planet
test "$baseline_hash" = "$(snapshot xlop_restore)"
echo "Same profile, memory, lore, signed region/geography, inventory and construction records through migration, restore, rollback and re-upgrade"
# Test the new game schema only on the already-verified restored copy.
# Keep the original synthetic database untouched by the new rest event.
printf 'WORLD_MIND_ENABLED=1\n' >> "$fixture/env"
restored up -d --wait
phase mind-start
restored restart api
restored up -d --wait
phase mind-restored
test "$baseline_hash" = "$(snapshot xlop_world)"
echo "Existing pairing works with optional needs after planet migration; needs survive restart"
