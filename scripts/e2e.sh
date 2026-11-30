#!/usr/bin/env bash
# Runs the browser (end-to-end) tests against a throwaway copy of the stack,
# loaded with a frozen copy of the dev database's real data.
#
# Usage: scripts/e2e.sh snapshot   copy the dev DB to ~/.cache/dsv-e2e/dinesafe.dump
#        scripts/e2e.sh run        build this checkout, start its stack, test it, delete it
#        scripts/e2e.sh clean      delete every leftover dsv-e2e-* stack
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
PORT= # set by find_port once the stack is up

# Every compose call, ours and lib.sh's apply_migrations, targets this stack.
export COMPOSE_PROJECT_NAME=$PROJECT
export COMPOSE_FILE=docker-compose.yml:tests/e2e/compose.e2e.yml

usage() {
  echo "usage: e2e.sh snapshot|run|clean" >&2
  exit 2
}

# All our compose calls for this stack go through here, so -p is never forgotten.
e2e_compose() {
  docker compose -p "$PROJECT" "$@"
}

# ---- Snapshot: copy the dev database ------------------------------------------

take_snapshot() {
  [[ $(docker inspect -f '{{.State.Running}}' "$DEV_DB_CONTAINER" 2>/dev/null) == true ]] \
    || die "the dev database isn't running. Start it with: scripts/deploy.sh dev"
  mkdir -p "$CACHE_DIR"
  echo "e2e: copying the dev database (this takes a minute)"
  # Write to .tmp first, so a failed dump leaves the old snapshot as it was.
  # shellcheck disable=SC2016 # $POSTGRES_* expand inside the container
  if ! docker exec "$DEV_DB_CONTAINER" sh -c 'pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >"$SNAPSHOT.tmp"; then
    rm -f "$SNAPSHOT.tmp"
    die "pg_dump failed. The old snapshot (if any) is unchanged."
  fi
  mv "$SNAPSHOT.tmp" "$SNAPSHOT"
  echo "e2e: snapshot saved: $SNAPSHOT ($(du -h "$SNAPSHOT" | cut -f1))"
}

# ---- Run: checks before starting -----------------------------------------------

check_snapshot() {
  [[ -f $SNAPSHOT ]] || die "no snapshot at $SNAPSHOT. Run make dsv-snapshot first."
  if [[ -n $(find "$SNAPSHOT" -mtime +"$MAX_SNAPSHOT_AGE_DAYS") ]]; then
    echo "e2e: warning: the snapshot is over $MAX_SNAPSHOT_AGE_DAYS days old. Run make dsv-snapshot for fresher data." >&2
  fi
}

check_test_tools() {
  [[ -x $E2E_PYTHON ]] || die "no browser test tools. Run make dsv-e2e, which installs them."
}

# ---- Run: the throwaway stack ---------------------------------------------------

start_stack() {
  echo "e2e: building this checkout and starting $PROJECT"
  if ! e2e_compose up -d --build --wait --wait-timeout 600; then
    e2e_compose logs --no-color --tail 50 >&2 || true
    die "the $PROJECT stack didn't start (logs above)"
  fi
}

# Docker picked a free port for nginx (compose.e2e.yml); ask which.
find_port() {
  local address
  address=$(e2e_compose port dsv-nginx 80) || die "can't find the $PROJECT stack's port"
  PORT=${address##*:}
  echo "e2e: $PROJECT is on http://localhost:$PORT"
}

# init.sql has already created the roles, so the grants come back as they were.
load_snapshot() {
  echo "e2e: loading the snapshot (this takes a minute)"
  # shellcheck disable=SC2016 # $POSTGRES_* expand inside the container
  e2e_compose exec -T dsv-db sh -c \
    'pg_restore --clean --if-exists --no-owner --single-transaction --exit-on-error -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
    <"$SNAPSHOT" || die "loading the snapshot failed"
}

migrate() {
  echo "e2e: applying this checkout's migrations to the real data"
  apply_migrations || die "a migration failed on the real data"
}

# Screenshots and the failure files (tests/e2e/conftest.py) go to one dir.
run_browser_tests() {
  local artifacts=tests/e2e/.artifacts
  echo "e2e: running the browser tests"
  DSV_E2E_URL="http://localhost:$PORT" DSV_E2E_ARTIFACTS=$artifacts "$E2E_PYTHON" -m pytest tests/e2e \
    --browser chromium --output "$artifacts" --screenshot only-on-failure
}

# --rmi local also deletes the images this run built; the build cache stays,
# so the next build is still fast.
teardown() {
  echo "e2e: removing $PROJECT and its data"
  e2e_compose down -v --rmi local --remove-orphans >/dev/null 2>&1 || true
}

run_e2e() {
  cd "$REPO_DIR"
  set -a
  # shellcheck source=/dev/null
  source tests/e2e/e2e.env-test
  set +a
  check_snapshot
  check_test_tools
  teardown # this checkout's leftover stack from a crashed run
  trap teardown EXIT
  trap 'exit 130' INT TERM
  start_stack
  find_port
  load_snapshot
  migrate
  run_browser_tests
}

# ---- Clean: every leftover stack -------------------------------------------------

# The name check is a second guard: never touch dsv (dev) or anything else.
clean_all() {
  local name
  for name in $(docker compose ls -a -q --filter name=dsv-e2e-); do
    [[ $name == dsv-e2e-* ]] || continue
    echo "e2e: removing $name"
    docker compose -p "$name" down -v --rmi local --remove-orphans >/dev/null 2>&1 || true
  done
}

# ---- Main ----------------------------------------------------------------------

[[ $# -eq 1 ]] || usage
case $1 in
  snapshot) take_snapshot ;;
  run) run_e2e ;;
  clean) clean_all ;;
  *) usage ;;
esac
