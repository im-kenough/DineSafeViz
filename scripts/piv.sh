#!/usr/bin/env bash
# Post-implementation verification (PIV): checks that a visitor can use the
# site, and each layer under it: Azure, the containers, the data and the VM's
# network isolation. Run it after a deploy. It only reads: it never changes the
# VM or Azure.
#
# The VM envs need ~/.config/dsv/<env>.env (the Azure login) and the SSH entry
# that `make dsv-vms` writes. dev uses Docker on this machine.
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
MIN_DISK_FREE=10 # percent

# Each Azure row: its key in piv-azure.sh's output, its label, and the healthy value.
AZURE_CHECKS=(
  "power|VM power|VM running"
  "provisioning|VM provisioning|Succeeded"
  "health|Resource Health|Available"
  "key_vault|Key Vault|Succeeded"
  "storage|storage account|Succeeded"
)
SERVICES=(dsv-tunnel dsv-nginx dsv-app dsv-db dsv-analytics)

# Set by set_site and start_logs.
ENV_NAME=
SITE_URL=
SITE_HOST= # empty on dev
LOG_DIR=
VM_NAME=    # empty on dev
SSH_CONFIG= # the file with the VM's Host entry
# Why SSH checks can't run, if they can't. Set by check_azure and check_ssh.
SSH_BLOCKED=
# Set by on_host.
HOST_OUT=
HOST_ERROR=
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

# The app VM's name, as in .github/workflows/vm-power.yml, and its SSH entry.
set_vm() {
  [[ $ENV_NAME != dev ]] || return 0
  VM_NAME=$(
    # shellcheck source=/dev/null
    source "infra/terraform/dsv/envs/$ENV_NAME/naming.conf"
    echo "vm-$DSV_WORKLOAD-$ENV_NAME-$DSV_REGION_CODE-001"
  )
  SSH_CONFIG=$HOME/.ssh/config.d/dsv-$ENV_NAME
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

# On dev, prints a SKIP row for a check that needs a VM: group $1, check $2.
# Returns 1 on the VM envs.
skip_on_dev() {
  [[ $ENV_NAME == dev ]] || return 1
  row "$1" SKIP "$2: dev has no VM"
}

# ---- Azure checks ----------------------------------------------------------------

# Why piv-azure.sh stopped: the last message from our own scripts. az's errors
# stay in the log, because they can hold IDs. This row can go in a public PR.
azure_error() {
  local message
  message=$(sed -nE 's/^(dsv-env|piv-azure): //p' "$LOG_DIR/azure.log" | tail -n 1 \
    | sed -E 's/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}/<id>/g')
  message=${message:-reading Azure failed, see azure.log}
  echo "${message//"$HOME"/"~"}"
}

check_azure() {
  local check key label expected value error=""
  if [[ $ENV_NAME != dev ]]; then
    infra/scripts/dsv-env.sh "$ENV_NAME" scripts/piv-azure.sh "$VM_NAME" \
      >"$LOG_DIR/azure.out" 2>"$LOG_DIR/azure.log" || error=$(azure_error)
  fi
  for check in "${AZURE_CHECKS[@]}"; do
    IFS='|' read -r key label expected <<<"$check"
    if skip_on_dev azure "$label"; then
      continue
    elif [[ -n $error ]]; then
      row azure FAIL "$label: $error"
      continue
    fi
    value=$(setting "$LOG_DIR/azure.out" "$key")
    if [[ $value == "$expected" ]]; then
      row azure PASS "$label: $value"
    elif [[ $key == power && $value =~ ^VM\ (stop|dealloc) ]]; then
      row azure FAIL "$label: VM is off ($value)"
      SSH_BLOCKED="not run: VM is off"
    else
      row azure FAIL "$label: ${value:-"can't read it, see azure.log"}"
    fi
  done
}

# ---- Commands on the host ----------------------------------------------------------

# Runs shell command $2 in the checkout on the host that runs the containers:
# the VM, or this machine on dev. Sets HOST_OUT to its output, saved with its
# errors in $1.log. If it fails, returns 1 and sets HOST_ERROR to the reason.
on_host() {
  local exit_code=0 log=$LOG_DIR/$1.log
  HOST_OUT=""
  HOST_ERROR=$SSH_BLOCKED
  [[ -z $HOST_ERROR ]] || return 1

  if [[ $ENV_NAME == dev ]]; then
    HOST_OUT=$(bash -c "set -o pipefail; $2" </dev/null 2>"$log") || exit_code=$?
  else
    # The Host entry sets the strict host key check.
    HOST_OUT=$(ssh -F "$SSH_CONFIG" -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=10 \
      "$VM_NAME" "cd ~/DineSafeViz || exit 1; set -o pipefail; $2" </dev/null 2>"$log") || exit_code=$?
  fi
  printf '%s\n' "$HOST_OUT" >>"$log"
  ((exit_code != 0)) || return 0

  HOST_ERROR="the command failed, see $1.log"
  # 255 is ssh's own error. Output cut off halfway can't be trusted.
  if [[ $ENV_NAME != dev ]] && ((exit_code == 255)); then
    HOST_OUT=""
    HOST_ERROR="not run: SSH failed, see $1.log"
  fi
  return 1
}

# ---- App checks --------------------------------------------------------------------

check_ssh() {
  if skip_on_dev app ssh; then
    return
  elif [[ -n $SSH_BLOCKED ]]; then
    row app FAIL "ssh: $SSH_BLOCKED"
  elif ! grep -qsxF "Host $VM_NAME" "$SSH_CONFIG"; then
    row app FAIL "ssh: no entry for $VM_NAME. Run make dsv-vms env=$ENV_NAME"
    SSH_BLOCKED="not run: no SSH entry"
  elif on_host ssh true; then
    row app PASS "ssh: connected"
  else
    row app FAIL "ssh: can't connect. Your home IP may have changed, see ssh.log"
    SSH_BLOCKED="not run: SSH failed"
  fi
}

# One row per service. dsv-analytics has no healthcheck, so running is enough.
check_services() {
  local service state
  on_host services 'docker compose ps -a --format json' || true
  for service in "${SERVICES[@]}"; do
    if [[ $service == dsv-tunnel ]] && skip_on_dev app "$service"; then
      continue
    elif [[ -n $HOST_ERROR ]]; then
      row app FAIL "$service: $HOST_ERROR"
      continue
    fi
    # Compose prints an array or one object per line, depending on its version.
    state=$(jq -r --arg service "$service" \
      'if type == "array" then .[] else . end | select(.Service == $service)
       | [.State, .Health // empty | select(. != "")] | join(", ")' \
      <<<"$HOST_OUT" 2>>"$LOG_DIR/services.log") || state="can't read its state, see services.log"
    case $state in
      running | "running, healthy") row app PASS "$service: $state" ;;
      *) row app FAIL "$service: ${state:-no container}" ;;
    esac
  done
}

check_out_of_memory() {
  local killed
  if ! on_host out-of-memory \
    "docker compose ps -aq | xargs docker inspect -f '{{.Name}} {{.State.OOMKilled}}'"; then
    row app FAIL "out of memory: $HOST_ERROR"
    return
  fi
  killed=$(sed -n 's/^\/*\(.*\) true$/\1/p' <<<"$HOST_OUT" | paste -sd ' ')
  if [[ -z $killed ]]; then
    row app PASS "out of memory: no container was killed"
  else
    row app FAIL "out of memory: killed $killed"
  fi
}

# Checks that image tag $1 is a commit on main. An older one passes, and says so.
check_stg_version() {
  local commit=${1#sha-} behind log=$LOG_DIR/version.log
  if [[ ! $1 =~ ^sha-[0-9a-f]{7}$ ]]; then
    row app FAIL "version: expected sha-<commit>, got ${1:-none}"
  elif ! git fetch --quiet origin main 2>>"$log"; then
    row app FAIL "version: $1, can't check it: git fetch failed, see version.log"
  elif ! git merge-base --is-ancestor "$commit" origin/main 2>>"$log"; then
    row app FAIL "version: $1 isn't a commit on origin/main"
  elif ! behind=$(git rev-list --count "$commit..origin/main" 2>>"$log"); then
    row app FAIL "version: $1, can't compare it with origin/main, see version.log"
  elif ((behind == 0)); then
    row app PASS "version: $1, the newest commit on main"
  else
    row app PASS "version: $1, on main but not the newest ($behind behind)"
  fi
}

check_version() {
  local wanted version
  if skip_on_dev app version; then
    return
  # The running container's image, not .env: a deploy that fails to pull has
  # already written the new version to .env.
  elif ! on_host version "docker inspect -f '{{.Config.Image}}' \"\$(docker compose ps -q dsv-app)\""; then
    row app FAIL "version: $HOST_ERROR"
    return
  fi
  # <registry>/dsv-app:<version>@sha256:<digest>
  version=${HOST_OUT%@*}
  version=${version##*:}
  if [[ $ENV_NAME == stg* ]]; then
    check_stg_version "$version"
    return
  fi
  # Image tags have no v (scripts/deploy.sh).
  wanted=$(sed -n 's/^dsv_ref: *//p' "infra/ansible/dsv/inventories/$ENV_NAME/group_vars/all.yml")
  if [[ v$version == "$wanted" ]]; then
    row app PASS "version: $version, matches dsv_ref $wanted"
  else
    row app FAIL "version: ${version:-none}, but dsv_ref is $wanted"
  fi
}

check_disk() {
  local used free
  if ! on_host disk 'df --output=pcent / | tail -n 1'; then
    row app FAIL "disk: $HOST_ERROR"
    return
  fi
  used=${HOST_OUT//[ %]/}
  if [[ ! $used =~ ^[0-9]+$ ]]; then
    row app FAIL "disk: can't read its use, see disk.log"
    return
  fi
  free=$((100 - used))
  if ((free >= MIN_DISK_FREE)); then
    row app PASS "disk: $free% free"
  else
    row app FAIL "disk: $free% free, needs at least $MIN_DISK_FREE%"
  fi
}

# ---- Data checks -------------------------------------------------------------------

# Runs SQL $2. $1 names the log. It sends lib.sh's db_psql along, so it doesn't
# depend on the version of lib.sh that's on the VM.
query() {
  on_host "$1" "$(declare -f db_psql)
db_psql -tA <<<'$2'"
}

check_data() {
  if ! query inspections "SELECT EXISTS (SELECT 1 FROM inspections)"; then
    row data FAIL "inspections: $HOST_ERROR"
  elif [[ $HOST_OUT == t ]]; then
    row data PASS "inspections: has rows"
  else
    row data FAIL "inspections: no rows"
  fi

  if ! query load_log "SELECT max(loaded_at)::date FROM load_log"; then
    row data FAIL "load_log: $HOST_ERROR"
  elif [[ -n $HOST_OUT ]]; then
    row data PASS "load_log: newest load $HOST_OUT"
  else
    row data FAIL "load_log: no loads"
  fi
}

# Checks that systemd unit $2 is active. $1 is the row's group.
check_unit() {
  if skip_on_dev "$1" "$2"; then
    return
  elif on_host "$2" "systemctl is-active $2"; then
    row "$1" PASS "$2: $HOST_OUT"
  else
    # is-active prints the state, and exits 3 if it isn't active.
    row "$1" FAIL "$2: ${HOST_OUT:-$HOST_ERROR}"
  fi
}

# Checks that the VM's systemd units are the ones in this checkout. Only
# make dsv-vms installs them, so a deploy leaves an old one in place.
check_unit_files() {
  local label="unit files" path unit admin wanted changed=""
  if skip_on_dev safe "$label"; then
    return
  fi
  admin=$(sed -n 's/^ansible_user: *//p' "infra/ansible/dsv/inventories/$ENV_NAME/group_vars/all.yml")
  for path in deploy/systemd/*; do
    unit=${path##*/}
    # systemctl cat fails if the unit isn't installed. Its first line is the path.
    on_host "$unit.file" "systemctl cat $unit" || true
    if [[ $HOST_ERROR == "not run:"* ]]; then
      row safe FAIL "$label: $HOST_ERROR"
      return
    fi
    # The same values that the Ansible role dsv_host fills in.
    wanted=$(sed -e "s|@ADMIN_USER@|$admin|" -e "s|@REPO_DIR@|/home/$admin/DineSafeViz|" \
      -e "s|@ENV@|$ENV_NAME|" "$path")
    [[ $(tail -n +2 <<<"$HOST_OUT") == "$wanted" ]] || changed+=" $unit"
  done
  if [[ -z $changed ]]; then
    row safe PASS "$label: same as in this checkout"
  else
    row safe FAIL "$label: not the ones in this checkout:$changed. Run make dsv-vms env=$ENV_NAME"
  fi
}

check_last_pipeline_run() {
  local label="last pipeline run" loaded active result started
  if skip_on_dev data "$label"; then
    return
  elif ! on_host last-run "systemctl show dsv-pipeline.service \
    -p LoadState -p ActiveState -p Result -p ExecMainStartTimestamp"; then
    row data FAIL "$label: $HOST_ERROR"
    return
  fi
  loaded=$(sed -n 's/^LoadState=//p' <<<"$HOST_OUT")
  active=$(sed -n 's/^ActiveState=//p' <<<"$HOST_OUT")
  result=$(sed -n 's/^Result=//p' <<<"$HOST_OUT")
  started=$(sed -n 's/^ExecMainStartTimestamp=//p' <<<"$HOST_OUT")
  if [[ $loaded != loaded ]]; then
    row data FAIL "$label: dsv-pipeline.service is ${loaded:-missing}"
  elif [[ $result != success ]]; then
    row data FAIL "$label: ${result:-no result}${started:+, started $started}"
  elif [[ $active == activating ]]; then
    row data PASS "$label: running now, started $started"
  elif [[ -z $started ]]; then
    # systemd forgets the last run at reboot.
    row data PASS "$label: hasn't run since the VM started"
  else
    row data PASS "$label: success, started $started"
  fi
}

# ---- Safety checks -----------------------------------------------------------------

# The request deploy.sh makes: a container must not reach IMDS, which hands out
# the VM's Azure tokens. wget's exit code is printed inside the container, so a
# request that was never made can't look like a blocked one.
check_imds() {
  local label="IMDS from a container"
  if skip_on_dev safe "$label"; then
    return
  elif ! on_host imds "docker compose exec -T dsv-nginx sh -c '
    wget -q -T 3 -O /dev/null --header \"Metadata: true\" \
      \"http://169.254.169.254/metadata/instance?api-version=2021-02-01\" 2>&1
    echo \"wget exit \$?\"'"; then
    row safe FAIL "$label: not tested: $HOST_ERROR"
  elif [[ $HOST_OUT == *"wget exit 0" || $HOST_OUT == *"server returned error"* ]]; then
    row safe FAIL "$label: reachable. On the VM, run: sudo systemctl restart dsv-imds-block"
  elif [[ $HOST_OUT == *"wget exit 1" ]]; then
    row safe PASS "$label: blocked"
  else
    row safe FAIL "$label: not tested: wget didn't run, see imds.log"
  fi
}

check_published_ports() {
  local label="published ports" published
  if skip_on_dev safe "$label"; then
    return
  elif ! on_host ports "docker ps --format '{{.Names}} {{.Ports}}'"; then
    row safe FAIL "$label: $HOST_ERROR"
    return
  fi
  # Published: 0.0.0.0:80->80/tcp. Only exposed: 80/tcp.
  published=$(sed -n 's/ .*->.*//p' <<<"$HOST_OUT" | paste -sd ' ')
  if [[ -z $published ]]; then
    row safe PASS "$label: none"
  else
    row safe FAIL "$label: $published"
  fi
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

cd "$REPO_DIR"
set_site
set_vm
start_logs

check_azure

check_ssh
check_services
check_out_of_memory
check_version
check_disk

check_data
check_unit data dsv-pipeline.timer
check_last_pipeline_run

check_unit safe dsv-imds-block.service
check_unit safe dsv-grafana-role-reset.timer
check_unit_files
check_imds
check_published_ports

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
