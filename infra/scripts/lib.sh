# shellcheck shell=bash
# Helpers shared by the scripts in infra/scripts. Source it; don't run it.
#
#   Messages     info, error, warn, die (from scripts/lib.sh)
#   Paths        REPO_DIR, the repo root (from scripts/lib.sh)
#   Checks       require_dsv_env
#   Names        load_naming, dsv_name
#   Cleanup      on_exit
#   Azure        az_login, put_secret, require_az_user, sp_object_id, has_role

# ---------------------------------------------------------------------------
# Globals
# ---------------------------------------------------------------------------

# Keep set -e on inside $(...), so a function whose output a script captures
# still stops at its first failed command.
shopt -s inherit_errexit

# Commands to run when the script exits, in the order they were added.
INFRA_EXIT_CMDS=()

# dsv-state-check.sh's exit code for "the check ran and found something"
# (leftovers, a leak). It differs from error codes, so iac-e2e.sh destroys
# stg02 only on this code, never on a setup error.
# shellcheck disable=SC2034
readonly STATE_CHECK_FAILED=10

# A lowercase Azure GUID (subscription, tenant or app ID), for [[ =~ ]] checks.
# shellcheck disable=SC2034
readonly GUID='^[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}$'

# One IPv4 address with no /mask, for [[ =~ ]] checks.
readonly IPV4_OCTET='(25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])'
# shellcheck disable=SC2034
readonly IPV4="^($IPV4_OCTET\\.){3}$IPV4_OCTET$"

# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------

# info, error, warn and die: one copy for every script in the repo.
# The path is from the repo root. Without it, shellcheck reads this line
# relative to bootstrap/ scripts and loops, taking ~45s per script.
# shellcheck source=scripts/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/../../scripts/lib.sh"

# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

# Dies unless every variable named in $@ is set. dsv-env.sh sets them, so a
# missing one means the script wasn't run through it.
require_dsv_env() {
  local var
  for var in "$@"; do
    [[ -n ${!var:-} ]] || die "run this through infra/scripts/dsv-env.sh"
  done
}

# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------

# Loads env $1's CAF name parts (DSV_WORKLOAD, DSV_LOCATION, DSV_REGION_CODE,
# DSV_INSTANCE) from its committed infra/terraform/dsv/envs/<env>/naming.conf.
# Exported, so dsv_name works in every script the caller runs.
load_naming() {
  local file=$REPO_DIR/infra/terraform/dsv/envs/$1/naming.conf
  [[ -f $file ]] || die "$file is missing. Copy another env's naming.conf and edit it."

  set -a
  # shellcheck source=/dev/null
  source "$file"
  set +a
}

# Prints the env's CAF name stem, like dsv-stg01-cac-001: rg-<stem>, kv-<stem>.
# Built like local.name in infra/terraform/dsv/10-infra
# (docs/ref/naming/naming-convention.md).
dsv_name() {
  require_dsv_env DSV_ENV DSV_WORKLOAD DSV_REGION_CODE DSV_INSTANCE
  echo "$DSV_WORKLOAD-$DSV_ENV-$DSV_REGION_CODE-$DSV_INSTANCE"
}

# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------

# Adds command string $1 to run at exit, even when the script fails.
on_exit() {
  INFRA_EXIT_CMDS+=("$1")
  trap infra_run_exit_cmds EXIT
}

infra_run_exit_cmds() {
  local cmd
  for cmd in "${INFRA_EXIT_CMDS[@]}"; do
    eval "$cmd" || true
  done
}

# ---------------------------------------------------------------------------
# Azure
# ---------------------------------------------------------------------------

# Signs az in as the Terraform service principal, in AZURE_CONFIG_DIR (set by
# dsv-env.sh), unless it already is. The secret reaches az through a file
# descriptor (Azure CLI's @file convention), never the command line. az
# saves the secret in AZURE_CONFIG_DIR, so the script signs out at exit,
# which deletes that copy.
az_login() {
  require_dsv_env AZURE_CONFIG_DIR
  mkdir -p "$AZURE_CONFIG_DIR"
  chmod 700 "$AZURE_CONFIG_DIR"

  if [[ $(az account show --query user.name -o tsv 2>/dev/null) != "$ARM_CLIENT_ID" ]]; then
    az login --service-principal --username "$ARM_CLIENT_ID" --tenant "$ARM_TENANT_ID" \
      --password @<(printf '%s' "$ARM_CLIENT_SECRET") -o none \
      || die "az login as the Terraform service principal failed"
  fi
  on_exit 'az logout >/dev/null 2>&1'

  az account set --subscription "$ARM_SUBSCRIPTION_ID" \
    || die "can't select subscription $ARM_SUBSCRIPTION_ID"
}

# Stores value $3 as secret $2 in Key Vault $1, unless it's already there. The
# value reaches az through a file descriptor, never the command line.
put_secret() {
  local vault=$1 name=$2 value=$3 current
  current=$(az keyvault secret show --vault-name "$vault" -n "$name" \
    --query value -o tsv 2>/dev/null) || current=""
  if [[ $current == "$value" ]]; then
    info "$vault already has $name"
    return
  fi
  az keyvault secret set --vault-name "$vault" -n "$name" \
    --value @<(printf '%s' "$value") -o none \
    || die "can't write $name to $vault"
  info "stored $name in $vault"
}

# Stops the script unless az is signed in as a user, not a service principal.
require_az_user() {
  [[ $(az account show --query user.type -o tsv) == user ]] || die "sign in as dsv-admin01, not a service principal"
}

# Prints the object ID of the service principal with app ID $1.
sp_object_id() {
  local sp
  sp=$(az ad sp show --id "$1" --query id -o tsv) && [[ -n $sp ]] \
    || die "no service principal with app ID $1"
  printf '%s\n' "$sp"
}

# Succeeds if principal $1 has role $3 at scope $2.
has_role() {
  [[ -n $(az role assignment list --assignee "$1" --role "$3" --scope "$2" --query '[0].id' -o tsv) ]]
}
