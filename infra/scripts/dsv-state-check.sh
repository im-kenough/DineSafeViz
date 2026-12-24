#!/usr/bin/env bash
# Read-only checks on one env's Terraform state. Changes nothing.
#
# Usage, through dsv-env.sh:
#   infra/scripts/dsv-env.sh stg02 infra/scripts/dsv-state-check.sh empty|gone|secrets
#
#   empty    Passes when no stack's state holds a resource.
#   gone     Passes when empty passes and rg-<dsv_name> doesn't exist.
#   secrets  Passes when no stack's state holds a Key Vault secret's value
#            or a storage account key. Names a leaked secret, never its value.
#
# make dsv-iac-e2e runs these on stg02; they work on any env.
# Exits 0 pass, 10 the check found something (leftovers, a leak), 2 bad
# arguments. Any other code means it couldn't check at all (for example a
# missing settings file or a failed az login).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

STACKS=(10-infra 15-cloudflare 20-vms)

# The env's Key Vault secrets: 10-infra makes the first five,
# dsv-put-tunnel-token.sh and dsv-put-dhi-login.sh the last two. Not
# dsv-dhi-username: it isn't secret, and a short name could match by chance.
SECRET_NAMES=(
  dsv-db-password dsv-db-migrator-password dsv-db-app-password
  dsv-db-grafana-password dsv-analytics-admin-password dsv-tunnel-token
  dsv-dhi-token
)

usage() {
  echo "usage: dsv-state-check.sh empty|gone|secrets" >&2
  exit 2
}

# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

# Saves each stack's state to $1/<stack>.json. A stack never applied gets an
# empty file.
pull_states() {
  local dir=$1 stack
  for stack in "${STACKS[@]}"; do
    "$REPO_DIR/infra/scripts/dsv-tf.sh" "$stack" pull > "$dir/$stack.json"
  done
}

# Prints how many resources state file $1 holds. An empty file holds none.
resource_count() {
  if [[ -s $1 ]]; then
    jq '.resources // [] | length' "$1"
  else
    echo 0
  fi
}

# ---------------------------------------------------------------------------
# Checks. Each takes the dir pull_states wrote. Returns on a pass, exits
# STATE_CHECK_FAILED (lib.sh) on a fail.
# ---------------------------------------------------------------------------

check_empty() {
  local dir=$1 stack count failed=0
  for stack in "${STACKS[@]}"; do
    count=$(resource_count "$dir/$stack.json")
    if ((count > 0)); then
      info "$stack in $DSV_ENV still has $count resources"
      failed=1
    fi
  done
  ((failed == 0)) || exit "$STATE_CHECK_FAILED"
  info "$DSV_ENV has no resources in any stack's state"
}

check_gone() {
  local dir=$1 group exists
  group=rg-$(dsv_name)
  check_empty "$dir"
  az_login
  # On its own line, so a failed az call stops the script as an error.
  exists=$(az group exists -n "$group")
  if [[ $exists != false ]]; then
    info "$group still exists"
    exit "$STATE_CHECK_FAILED"
  fi
  info "$group is gone"
}

# grep -f reads each secret from a pipe, so no value is on a command line.
check_secrets() {
  local dir=$1 name value keys rc leaks=0 vault
  vault=kv-$(dsv_name)
  az_login
  for name in "${SECRET_NAMES[@]}"; do
    value=$(az keyvault secret show --vault-name "$vault" -n "$name" --query value -o tsv)
    # An empty pattern would match every line: a false LEAK.
    # So an empty secret is an error, and blank lines inside one are dropped.
    [[ -n $value ]] || die "$name is empty in $vault"
    # grep exits 0 found, 1 not found, 2 error. An error must not read as clean.
    rc=0
    grep -qFf <(printf '%s\n' "$value" | grep -v '^$') "$dir"/*.json || rc=$?
    ((rc <= 1)) || die "couldn't search the state for $name"
    if ((rc == 0)); then
      info "LEAK: $name"
      leaks=1
    else
      info "clean: $name"
    fi
  done
  keys=$(jq -s '[.[] | .. | objects | (.primary_access_key?, .secondary_access_key?)
                 | select(. != null and . != "")] | length' "$dir"/*.json)
  info "storage keys in state: $keys"
  ((leaks == 0 && keys == 0)) || exit "$STATE_CHECK_FAILED"
}

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

main() {
  [[ $# -eq 1 ]] || usage
  case $1 in empty | gone | secrets) ;; *) usage ;; esac
  require_dsv_env DSV_ENV

  # mktemp -d makes the dir mode 700. State copies are deleted at exit.
  local dir
  dir=$(mktemp -d)
  on_exit "rm -rf $(printf '%q' "$dir")"

  pull_states "$dir"
  "check_$1" "$dir"
}

main "$@"
