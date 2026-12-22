#!/usr/bin/env bash
# Runs CI's lint and test checks on this machine before a push, so breakage
# shows up here instead of in the PR. Runs the browser tests too when anything
# they build from (src/, docker-compose*.yml, tests/e2e/) changed since
# origin/main, committed or not. Skips every check when only files no local
# check reads changed (docs/, README.md, .zap/, .gitleaksignore).
#
# Usage: scripts/local-ci.sh            every check, browser tests if their stack changed
#        scripts/local-ci.sh --no-e2e   every check, never the browser tests
#
# Called by `make dsv-local-ci` and the pre-commit pre-push hook. The lint
# and test tools come from the repo's .venv (requirements-ci.txt) when it
# exists, ahead of anything else on PATH, so a hook never runs an old system
# pytest or misses actionlint. This doesn't replace CI:
# CI still runs every check on the PR.
#
# Exit codes: 0 ok, 1 a check failed, 2 usage.
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

# Files no local check reads: docs, the top-level README, the ZAP rules (only
# the DAST workflow uses them) and .gitleaksignore (only gitleaks, which runs
# in the pre-commit hook and CI). A change to these alone skips every check.
UNCHECKED_PATHS='^(docs/|README\.md$|\.zap/|\.gitleaksignore$)'

# Files the browser tests' stack is built from (same regex as ci.yml's changes job).
APP_PATHS='^(src/|scripts/|deploy/|docker-compose|tests/e2e/)'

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

# ---- What changed since origin/main --------------------------------------------

# Prints the files changed since origin/main, one per line, or fails when there's
# no origin/main to diff against. --merge-base diffs the working tree, so
# uncommitted changes count too; ls-files adds new files not yet git added.
changed_files() {
  git diff --name-only --merge-base origin/main 2>/dev/null || return 1
  git ls-files --others --exclude-standard
}

# True when something changed and every changed file ($1) is in UNCHECKED_PATHS.
only_unchecked_changed() {
  [[ -n $1 ]] && ! grep -qvE "$UNCHECKED_PATHS" <<<"$1"
}

# True when the browser tests' stack is in the changed files ($1), or when we
# can't tell (no origin/main), so they run rather than skip silently.
app_changed() {
  [[ $can_diff == false ]] || grep -qE "$APP_PATHS" <<<"$1"
}

# ---- Main ---------------------------------------------------------------------

run_e2e=true
case $# in
  0) ;;
  1) [[ $1 == --no-e2e ]] || usage; run_e2e=false ;;
  *) usage ;;
esac

cd "$REPO_DIR"
can_diff=true
if ! changed=$(changed_files); then
  info "can't diff against origin/main, running every check"
  can_diff=false
  changed=
fi
if only_unchecked_changed "$changed"; then
  info "only docs or other unchecked files changed: skipping the checks (CI still runs them on the PR)"
  exit 0
fi

if [[ -d $REPO_DIR/.venv/bin ]]; then
  PATH=$REPO_DIR/.venv/bin:$PATH
fi
lint
unit_tests
if [[ $run_e2e == true ]] && app_changed "$changed"; then
  scripts/e2e.sh run || die "the browser tests failed"
else
  info "skipping the browser tests"
fi
info "all checks passed"
