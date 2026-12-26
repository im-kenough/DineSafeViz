#!/usr/bin/env bash
# Runs the browser (end-to-end) tests against a throwaway copy of the stack,
# loaded with a frozen copy of the dev database's real data.
#
# Usage: scripts/e2e.sh snapshot           copy the dev DB to ~/.cache/dsv-e2e/dinesafe.dump
#        scripts/e2e.sh ci-dataset         write a small sample of the dev DB's inspections
#                                          to tests/e2e/ci-dataset/inspections.csv.gz (committed)
#        scripts/e2e.sh images             pull and build the stack's images, so a later run starts sooner
#        scripts/e2e.sh run                build this checkout, start its stack, test it, delete it
#        scripts/e2e.sh run --ci-dataset   same, loaded with the committed sample, not the snapshot
#                                          (CI has no snapshot)
#        scripts/e2e.sh clean              delete every leftover dsv-e2e-* stack
#
# Each checkout (e.g. each factory worktree) gets its own Compose project,
# dsv-e2e-<id>, on a port Docker picks. So runs go side by side, and the dev
# stack (dsv, port 8080) and its data are never touched.
# See docs/how-to/test/local-testing.md.
#
# Exit codes: 0 ok, 1 error or failed tests, 2 usage, 130 interrupted.
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

# ---- Settings ----------------------------------------------------------------

# Same checkout, same name, so a rerun cleans up its own crashed run.
PROJECT="dsv-e2e-$(printf '%s' "$REPO_DIR" | sha256sum | cut -c1-8)"
DEV_DB_CONTAINER=dsv-dsv-db-1
CACHE_DIR="$HOME/.cache/dsv-e2e"
SNAPSHOT="$CACHE_DIR/dinesafe.dump"
# make sets E2E_VENV (infra/make/test.mk); the default is for runs outside make.
E2E_PYTHON="${E2E_VENV:-$CACHE_DIR/venv}/bin/python"
MAX_SNAPSHOT_AGE_DAYS=30
CI_DATASET=tests/e2e/ci-dataset/inspections.csv.gz # relative to the repo root
MAX_CI_DATASET_BYTES=2097152 # 2 MB: keep real data in git small
PORT= # set by find_port once the stack is up

# Every compose call, ours and lib.sh's apply_migrations, targets this stack.
export COMPOSE_PROJECT_NAME=$PROJECT
export COMPOSE_FILE=docker-compose.yml:tests/e2e/compose.e2e.yml

usage() {
  echo "usage: e2e.sh snapshot|ci-dataset|images|run [--ci-dataset]|clean" >&2
  exit 2
}

# All our compose calls for this stack go through here, so -p is never forgotten.
e2e_compose() {
  docker compose -p "$PROJECT" "$@"
}

# ---- Snapshot: copy the dev database ------------------------------------------

check_dev_db() {
  [[ $(docker inspect -f '{{.State.Running}}' "$DEV_DB_CONTAINER" 2>/dev/null) == true ]] \
    || die "the dev database isn't running. Start it with: scripts/deploy.sh dev"
}

take_snapshot() {
  check_dev_db
  mkdir -p "$CACHE_DIR"
  info "copying the dev database (this takes a minute)"
  # Write to .tmp first, so a failed dump leaves the old snapshot as it was.
  # shellcheck disable=SC2016 # $POSTGRES_* expand inside the container
  if ! docker exec "$DEV_DB_CONTAINER" sh -c 'pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >"$SNAPSHOT.tmp"; then
    rm -f "$SNAPSHOT.tmp"
    die "pg_dump failed. The old snapshot (if any) is unchanged."
  fi
  mv "$SNAPSHOT.tmp" "$SNAPSHOT"
  info "snapshot saved: $SNAPSHOT ($(du -h "$SNAPSHOT" | cut -f1))"
}

# ---- CI dataset: a small committed sample of real rows ----------------------------

# The inspections columns (src/dsv-db/init.sql) except id, which SERIAL fills.
INSPECTION_COLUMNS="establishment_id, inspection_id, establishment_name, establishment_type, \
establishment_address, infraction_details, infraction_category, inspection_date, severity, \
action, outcome, outcome_date, amount_fined, latitude, longitude, unique_id, \
establishment_status, min_inspections_per_year, street, unit, postal_code"

# Every row of the picked establishments, in a fixed order so the same DB gives
# the same file. Picked: the first 60 pizza places with a map pin (more than
# one page of search results, SEARCH_LIMIT = 50 in app.py), plus about 1 in 50
# of all establishments (a stable hash slice) so every quarter has rows.
CI_DATASET_SQL="COPY (SELECT $INSPECTION_COLUMNS FROM inspections \
WHERE establishment_id IN (SELECT DISTINCT establishment_id FROM inspections \
WHERE establishment_name ILIKE '%pizza%' AND latitude IS NOT NULL AND longitude IS NOT NULL \
ORDER BY establishment_id LIMIT 60) \
OR hashtext(establishment_id) % 50 = 0 \
ORDER BY establishment_id, inspection_date, id) TO STDOUT WITH CSV HEADER"

take_ci_dataset() {
  check_dev_db
  cd "$REPO_DIR"
  local tmp="$CI_DATASET.tmp" size
  info "copying a sample of the dev database to $CI_DATASET"
  # gzip -n leaves out the name and time, so the same data gives the same bytes.
  # shellcheck disable=SC2016 # $POSTGRES_* expand inside the container
  if ! docker exec "$DEV_DB_CONTAINER" sh -c \
    'psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"' psql "$CI_DATASET_SQL" \
    | gzip -n >"$tmp"; then
    rm -f "$tmp"
    die "the copy failed. The old CI dataset (if any) is unchanged."
  fi
  size=$(stat -c %s "$tmp")
  if ((size > MAX_CI_DATASET_BYTES)); then
    rm -f "$tmp"
    die "the sample is $size bytes, over the $MAX_CI_DATASET_BYTES byte limit. The old CI dataset is unchanged."
  fi
  mv "$tmp" "$CI_DATASET"
  info "CI dataset saved: $CI_DATASET ($size bytes)"
}

# ---- Run: checks before starting -----------------------------------------------

check_snapshot() {
  [[ -f $SNAPSHOT ]] || die "no snapshot at $SNAPSHOT. Run make dsv-snapshot first."
  if [[ -n $(find "$SNAPSHOT" -mtime +"$MAX_SNAPSHOT_AGE_DAYS") ]]; then
    warn "the snapshot is over $MAX_SNAPSHOT_AGE_DAYS days old. Run make dsv-snapshot for fresher data."
  fi
}

check_ci_dataset() {
  [[ -f $CI_DATASET ]] || die "no CI dataset at $CI_DATASET. Run make dsv-ci-dataset first."
}

check_test_tools() {
  [[ -x $E2E_PYTHON ]] || die "no browser test tools. Run make dsv-e2e, which installs them."
}

# ---- Run: the throwaway stack ---------------------------------------------------

# Compose fills in docker-compose.yml from these fake settings, not .env.
load_settings() {
  set -a
  # shellcheck source=/dev/null
  source tests/e2e/e2e.env-test
  set +a
}

# Pulls and builds side by side: `up --build` does one after the other.
prepare_images() {
  local pull_pid
  info "pulling the images and building this checkout"
  e2e_compose pull --quiet --policy missing --ignore-buildable &
  pull_pid=$!
  e2e_compose build || { wait; die "building this checkout failed"; }
  wait "$pull_pid" || die "pulling the images failed"
}

start_stack() {
  info "starting $PROJECT"
  if ! e2e_compose up -d --wait --wait-timeout 600; then
    e2e_compose logs --no-color --tail 50 >&2 || true
    die "the $PROJECT stack didn't start (logs above)"
  fi
}

# Docker picked a free port for nginx (compose.e2e.yml); ask which.
find_port() {
  local address
  address=$(e2e_compose port dsv-nginx 80) || die "can't find the $PROJECT stack's port"
  PORT=${address##*:}
  info "$PROJECT is on http://localhost:$PORT"
}

# set_up_db has already created the roles, so the grants come back as they were.
# A snapshot from before migration 007 has no establishment_search, so --clean
# wouldn't drop it, and its indexes would stop --clean from dropping pg_trgm.
# migrate creates and fills it again.
load_snapshot() {
  info "loading the snapshot"
  db_psql -q <<<"DROP TABLE IF EXISTS establishment_search" || die "clearing the search table failed"
  # shellcheck disable=SC2016 # $POSTGRES_* expand inside the container
  e2e_compose exec -T dsv-db sh -c \
    'pg_restore --clean --if-exists --no-owner --single-transaction --exit-on-error -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
    <"$SNAPSHOT" || die "loading the snapshot failed"
}

# A fresh stack's inspections is empty (set_up_db); TRUNCATE makes sure.
load_ci_dataset() {
  info "loading the CI dataset"
  # shellcheck disable=SC2016 # $POSTGRES_* expand inside the container
  gunzip -c "$CI_DATASET" | e2e_compose exec -T dsv-db sh -c \
    'psql -X -q -v ON_ERROR_STOP=1 --single-transaction -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "TRUNCATE inspections" -c "$1"' \
    psql "COPY inspections ($INSPECTION_COLUMNS) FROM STDIN WITH CSV HEADER" \
    || die "loading the CI dataset failed"
}

migrate() {
  info "applying this checkout's migrations to the real data"
  apply_migrations || die "a migration failed on the real data"
}

# Screenshots and the failure files (tests/e2e/conftest.py) go to one dir.
run_browser_tests() {
  local artifacts=tests/e2e/.artifacts
  info "running the browser tests"
  DSV_E2E_URL="http://localhost:$PORT" DSV_E2E_ARTIFACTS=$artifacts "$E2E_PYTHON" -m pytest tests/e2e \
    --browser chromium --output "$artifacts" --screenshot only-on-failure
}

# --rmi local also deletes the images this run built; the build cache stays,
# so the next build is still fast.
teardown() {
  info "removing $PROJECT and its data"
  e2e_compose down -v --rmi local --remove-orphans >/dev/null 2>&1 || true
}

# $1: --ci-dataset to load the committed sample instead of the snapshot.
run_e2e() {
  local data=snapshot
  [[ ${1:-} == --ci-dataset ]] && data=ci_dataset
  cd "$REPO_DIR"
  load_settings
  "check_$data"
  check_test_tools
  teardown # this checkout's leftover stack from a crashed run
  trap teardown EXIT
  trap 'exit 130' INT TERM
  prepare_images
  start_stack
  find_port
  set_up_db || die "setting up the empty database failed"
  "load_$data"
  migrate
  run_browser_tests
}

# CI runs this while it installs the browser test tools.
run_images() {
  cd "$REPO_DIR"
  load_settings
  prepare_images
}

# ---- Clean: every leftover stack -------------------------------------------------

# The name check is a second guard: never touch dsv (dev) or anything else.
clean_all() {
  local name
  for name in $(docker compose ls -a -q --filter name=dsv-e2e-); do
    [[ $name == dsv-e2e-* ]] || continue
    info "removing $name"
    docker compose -p "$name" down -v --rmi local --remove-orphans >/dev/null 2>&1 || true
  done
}

# ---- Main ----------------------------------------------------------------------

[[ $# -eq 1 || ($# -eq 2 && $1 == run && $2 == --ci-dataset) ]] || usage
case $1 in
  snapshot) take_snapshot ;;
  ci-dataset) take_ci_dataset ;;
  images) run_images ;;
  run) run_e2e "${2:-}" ;;
  clean) clean_all ;;
  *) usage ;;
esac
