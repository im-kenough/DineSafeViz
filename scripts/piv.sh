#!/usr/bin/env bash
# Post-implementation verification (PIV): checks from outside that a visitor
# can use the site. Run it after a deploy. It only sends GET requests, and
# needs no secrets.
#
# Usage: scripts/piv.sh dev|stg01|stg02|prod01
#
# Prints one row per check (PASS, FAIL or SKIP), then the result. A failed
# check never stops the later ones.
# Logs: ~/.cache/dsv-piv/<env>/<UTC time>/ holds the summary, each check's
# full output, and the browser tests' screenshots and page HTML.
#
# Exit codes: 0 nothing failed, 1 a check failed, 2 usage, 130 interrupted.
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

# ---- Settings ----------------------------------------------------------------

E2E_VENV=$HOME/.cache/dsv-e2e/venv # made by infra/make/test.mk
CURL_MAX_TIME=20                   # seconds per request
MIN_CERT_DAYS=14

# Set by set_site and start_logs.
ENV_NAME=
SITE_URL=
SITE_HOST= # empty on dev
LOG_DIR=
# Set by row when a check fails.
FAILURES=0

usage() {
  echo "usage: piv.sh dev|stg01|stg02|prod01" >&2
  exit 2
}

# The site's address: localhost for dev, else the hostname Terraform gave it.
set_site() {
  if [[ $ENV_NAME == dev ]]; then
    SITE_URL=http://localhost:8080
    return
  fi
  local tfvars=$REPO_DIR/infra/terraform/dsv/envs/$ENV_NAME/15-cloudflare.tfvars
  SITE_HOST=$(sed -n 's/^hostname *= *"\(.*\)".*/\1/p' "$tfvars")
  [[ -n $SITE_HOST ]] || die "hostname is missing from $tfvars"
  SITE_URL=https://$SITE_HOST
}

# ---- Logs and rows -------------------------------------------------------------

start_logs() {
  LOG_DIR=$HOME/.cache/dsv-piv/$ENV_NAME/$(date -u +%Y%m%dT%H%M%SZ)
  mkdir -p "$LOG_DIR"
  info "checking $SITE_URL"
}

# Shows a line and saves it in the summary.
summary() {
  echo "$*" | tee -a "$LOG_DIR/summary.txt"
}

# Prints one check's row: group $1, result $2 (PASS, FAIL or SKIP), text $3.
row() {
  [[ $2 != FAIL ]] || FAILURES=$((FAILURES + 1))
  summary "$(printf '%-8s %-4s  %s' "$1" "$2" "$3")"
}

# ---- Site checks -----------------------------------------------------------------

# GETs URL $2 without following redirects. Saves curl's output to $1.log and
# the page to $1.body. Sets CURL_EXIT, REDIRECT (the redirect's target, if any)
# and STATUS: the HTTP status, or why there was no answer.
# -q ignores ~/.curlrc, which could turn off certificate checks.
fetch() {
  local out log=$LOG_DIR/$1.log
  CURL_EXIT=0
  out=$(curl -q -sSv --max-time "$CURL_MAX_TIME" -o "$LOG_DIR/$1.body" \
    -w '%{http_code} %{redirect_url}' "$2" 2>"$log") || CURL_EXIT=$?
  STATUS=${out%% *}
  REDIRECT=${out#* }
  if ((CURL_EXIT != 0)); then
    STATUS="no answer ($(grep '^curl: ' "$log" | tail -n 1 || true))"
  fi
}

# Checks that path $2 returns status $3. $1 names the log.
check_status() {
  fetch "$1" "$SITE_URL$2"
  if [[ $STATUS == "$3" ]]; then
    row site PASS "$2: $STATUS"
  else
    row site FAIL "$2: expected $3, got $STATUS"
  fi
}

# curl refuses an invalid certificate (exit 60), and its -v output has the
# expiry date of a valid one.
check_certificate() {
  if [[ $ENV_NAME == dev ]]; then
    row site SKIP "certificate: dev has no HTTPS"
    return
  fi
  local expires expires_at seconds_left text
  fetch certificate "$SITE_URL/"
  if ((CURL_EXIT == 60)); then
    row site FAIL "certificate: not valid: $STATUS"
    return
  fi
  expires=$(sed -n 's/^\* *expire date: //p' "$LOG_DIR/certificate.log" | tr -d '\r')
  # date reads an empty string as today, so check for that first.
  if [[ -z $expires ]] || ! expires_at=$(date -d "$expires" +%s 2>/dev/null); then
    row site FAIL "certificate: can't read its expiry date (site status: $STATUS)"
    return
  fi
  seconds_left=$((expires_at - $(date +%s)))
  text="certificate: $((seconds_left / 86400)) days left (expires $expires)"
  if ((seconds_left > MIN_CERT_DAYS * 86400)); then
    row site PASS "$text"
  else
    row site FAIL "$text, needs more than $MIN_CERT_DAYS"
  fi
}

check_www_redirect() {
  fetch www-redirect "https://www.$SITE_HOST/"
  if [[ $STATUS == 301 && $REDIRECT == "$SITE_URL/" ]]; then
    row site PASS "www redirect: 301 to $REDIRECT"
  else
    row site FAIL "www redirect: expected 301 to $SITE_URL/, got $STATUS${REDIRECT:+ to $REDIRECT}"
  fi
}

# Only the VMs block Grafana's sign-in page (src/dsv-nginx/snippets/vm-public.conf).
check_login_blocked() {
  if [[ $ENV_NAME == dev ]]; then
    row site SKIP "/analytics/login: open on dev"
    return
  fi
  check_status analytics-login /analytics/login 404
}

# ---- Browser tests ---------------------------------------------------------------

# Installs the browser test tools if they're missing. Returns 1 if that fails.
install_test_tools() {
  local installed=$E2E_VENV/.installed
  [[ ! -f $installed ]] || return 0
  info "installing the browser test tools (this takes a minute)"
  make -C "$REPO_DIR" "$installed" >"$LOG_DIR/install.log" 2>&1
}

# The names of the failed tests in pytest log $1, on one line. ERROR lines are
# tests that failed in setup or teardown, or a file that didn't load.
failed_tests() {
  sed -nE '/^(FAILED|ERROR) tests\//{s/^[A-Z]+ //; s/^[^: ]*:://; s/ - .*//; p}' "$1" \
    | sort -u | paste -sd ' '
}

# Runs one browser test file, $1 (relative to the repo root).
run_browser_file() {
  local name failed exit_code=0
  name=$(basename "$1" .py)
  local log=$LOG_DIR/$name.log artifacts=$LOG_DIR/browser/$name
  (
    cd "$REPO_DIR"
    DSV_E2E_URL=$SITE_URL DSV_E2E_ARTIFACTS=$artifacts "$E2E_VENV/bin/python" -m pytest "$1" \
      --color no --browser chromium --output "$artifacts" --screenshot only-on-failure
  ) >"$log" 2>&1 || exit_code=$?
  if ((exit_code == 0)); then
    row browser PASS "$name"
    return
  fi
  failed=$(failed_tests "$log")
  row browser FAIL "$name: ${failed:-pytest exited $exit_code, see $name.log}"
}

# $1: the status /healthz returned. If it isn't 200, every browser test would
# fail slowly, so they aren't run.
check_browser() {
  local path blocked=""
  if [[ $1 != 200 ]]; then
    blocked="not run: /healthz didn't return 200"
  elif ! install_test_tools; then
    blocked="not run: installing the browser test tools failed, see install.log"
  fi
  for path in "$REPO_DIR"/tests/e2e/test_*.py; do
    if [[ -n $blocked ]]; then
      row browser FAIL "$(basename "$path" .py): $blocked"
    else
      run_browser_file "${path#"$REPO_DIR/"}"
    fi
  done
}

# ---- Main ----------------------------------------------------------------------

[[ $# -eq 1 ]] || usage
case $1 in
  dev | stg01 | stg02 | prod01) ENV_NAME=$1 ;;
  *) usage ;;
esac
trap 'exit 130' INT TERM # pytest handles Ctrl-C itself, so stop here too

set_site
start_logs
check_certificate
check_status healthz /healthz 200
healthz_status=$STATUS
check_status readyz /readyz 200
[[ $ENV_NAME != prod01 ]] || check_www_redirect
check_login_blocked
check_browser "$healthz_status"

if ((FAILURES > 0)); then
  summary "result: FAIL ($FAILURES failed)"
else
  summary "result: PASS"
fi
info "logs: $LOG_DIR"
((FAILURES == 0))
