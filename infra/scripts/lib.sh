# shellcheck shell=bash
# Helpers shared by the scripts in infra/scripts.

# The repo root, however the script was called. Used by the scripts that
# source this file.
# shellcheck disable=SC2034
INFRA_REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)

# Prints "<script name>: $*" to stderr and exits 1.
die() {
  local name=${0##*/}
  echo "${name%.sh}: $*" >&2
  exit 1
}

# Commands to run when the script exits, in the order they were added.
INFRA_EXIT_CMDS=()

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

# Signs az in as the Terraform service principal, in AZURE_CONFIG_DIR (set by
# dsv-env.sh), unless it already is. The secret reaches az through a file
# descriptor (Azure CLI's @file convention), never the command line. az
# saves the secret in AZURE_CONFIG_DIR, so the script signs out at exit,
# which deletes that copy.
az_login() {
  [[ -n ${AZURE_CONFIG_DIR:-} ]] || die "run this through infra/scripts/dsv-env.sh"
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
