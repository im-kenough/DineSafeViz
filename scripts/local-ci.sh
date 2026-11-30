#!/usr/bin/env bash
# Runs CI's lint and test checks on this machine before a push, so breakage
# shows up here instead of in the PR. Runs the browser tests too when the app
# (src/dsv-app/) changed since origin/main.
#
# Usage: scripts/local-ci.sh            every check, browser tests if the app changed
#        scripts/local-ci.sh --no-e2e   every check, never the browser tests
#
# Called by `make dsv-local-ci` and the pre-commit pre-push hook. The lint
# tools must be on PATH (requirements-ci.txt). This doesn't replace CI:
# CI still runs every check on the PR.
#
# Exit codes: 0 ok, 1 a check failed, 2 usage.
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

usage() {
  echo "usage: local-ci.sh [--no-e2e]" >&2
  exit 2
}

# ---- Checks (same commands and order as .github/workflows/ci.yml) -----------

# Runs one check, and stops the script with exit 1 if it fails.
check() {
  "$@" || die "failed: $*"
}

lint() {
  check ruff check .
  # In a pipeline, check's die ends the subshell; pipefail and set -e pass it on.
  git ls-files -z '*.sh' 'tests/fakes/*' | check xargs -0 shellcheck
  check yamllint .
  check actionlint
  check zizmor .
}

unit_tests() {
  check pytest tests
  check pytest src/dsv-app/tests
  check pytest src/dsv-pipeline/tests
}

# True when the app changed since origin/main, or when we can't tell
# (no origin/main), so the browser tests run rather than skip silently.
app_changed() {
  local changed
  if ! changed=$(git diff --name-only origin/main...HEAD 2>/dev/null); then
    echo "local-ci: can't diff against origin/main, running the browser tests anyway"
    return 0
  fi
  grep -q '^src/dsv-app/' <<<"$changed"
}

# ---- Main ---------------------------------------------------------------------

run_e2e=true
case $# in
  0) ;;
  1) [[ $1 == --no-e2e ]] || usage; run_e2e=false ;;
  *) usage ;;
esac

cd "$REPO_DIR"
lint
unit_tests
if [[ $run_e2e == true ]] && app_changed; then
  scripts/e2e.sh run || die "the browser tests failed"
else
  echo "local-ci: skipping the browser tests"
fi
echo "local-ci: all checks passed"
