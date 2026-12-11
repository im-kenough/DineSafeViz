#!/usr/bin/env bash
# Lets your current home IP (TF_VAR_home_ip) through the env's Key Vault
# firewall, if the vault exists and doesn't allow it yet.
#
# Usage, through dsv-env.sh (make dsv-infra runs it before 10-infra):
#   infra/scripts/dsv-env.sh stg02 infra/scripts/dsv-kv-allow-home-ip.sh
#
# Terraform refreshes the vault's secrets through the data plane, and the
# firewall blocks that from an IP it doesn't allow. So after your IP changes,
# the plan would fail before it could update the firewall. This adds the new
# IP through the control plane (which the firewall doesn't cover). The
# 10-infra apply that follows removes the old IP.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

# Succeeds if Key Vault $1 exists. Dies if az can't tell, so a failed call
# doesn't read as "no vault yet".
vault_exists() {
  local names
  names=$(az keyvault list --query "[?name=='$1'].name" -o tsv) \
    || die "can't list the Key Vaults to look for $1"
  [[ -n $names ]]
}

# Succeeds if Key Vault $1's firewall already allows IP $2.
vault_allows_ip() {
  local vault=$1 ip=$2 rules
  rules=$(az keyvault show -n "$vault" --query 'properties.networkAcls.ipRules[].value' -o tsv) \
    || die "can't read the firewall rules of $vault"
  grep -qxF -e "$ip" -e "$ip/32" <<<"$rules"
}

# Adds IP $2 to Key Vault $1's firewall.
allow_ip() {
  local vault=$1 ip=$2
  az keyvault network-rule add -n "$vault" --ip-address "$ip/32" -o none \
    || die "can't add $ip to the $vault firewall"
}

main() {
  require_dsv_env DSV_ENV TF_VAR_home_ip
  local vault
  vault=kv-$(dsv_name)
  # dsv-env.sh sets it (checked above).
  # shellcheck disable=SC2154
  local ip=$TF_VAR_home_ip

  az_login
  if ! vault_exists "$vault"; then
    info "$vault doesn't exist yet; 10-infra creates it"
    return
  fi
  if vault_allows_ip "$vault" "$ip"; then
    info "$vault already allows $ip"
    return
  fi

  allow_ip "$vault" "$ip"
  info "$vault now allows $ip; 10-infra removes the old address"
}

main "$@"
