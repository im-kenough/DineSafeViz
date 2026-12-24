#!/usr/bin/env bash
# Copies the Docker Hardened Images (dhi.io) login into the env's Key Vault as
# dsv-dhi-username and dsv-dhi-token, where scripts/fetch-secrets.sh reads it.
#
# Usage, through dsv-env.sh (make dsv-infra runs it after 10-infra):
#   infra/scripts/dsv-env.sh stg01 infra/scripts/dsv-put-dhi-login.sh
#
# DHI_USERNAME and DHI_TOKEN come from ~/.config/dsv/<env>.env. The values reach
# az through file descriptors, never a command line. It writes a new secret
# version only when a value changed, so a rerun changes nothing.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

# Stores value $3 as secret $2 in Key Vault $1, unless it's already there.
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

main() {
  require_dsv_env DSV_ENV
  [[ -n ${DHI_USERNAME:-} && -n ${DHI_TOKEN:-} ]] \
    || die "DHI_USERNAME and DHI_TOKEN are missing from ~/.config/dsv/$DSV_ENV.env. See infra/scripts/dsv.env-example."
  local vault
  vault=kv-$(dsv_name)

  az_login
  put_secret "$vault" dsv-dhi-username "$DHI_USERNAME"
  put_secret "$vault" dsv-dhi-token "$DHI_TOKEN"
}

main "$@"
