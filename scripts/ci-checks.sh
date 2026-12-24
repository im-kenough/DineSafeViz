# shellcheck shell=bash
# CI rules shared by scripts/local-ci.sh, `make dsv-check` and ci.yml, so each
# lives in one place. Sourced, not run, from the repo root; needs nothing else.

# Lints every tracked shell script, plus the test fakes, with shellcheck.
lint_shell() {
  git ls-files -z '*.sh' 'tests/fakes/*' | xargs -0 shellcheck
}

# Succeeds when a path on stdin (one per line) is one the browser tests'
# stack is built from. grep exits 1 when none is: no app change.
is_app_path_change() {
  grep -qE '^(src/|scripts/|deploy/|docker-compose|tests/e2e/)'
}
