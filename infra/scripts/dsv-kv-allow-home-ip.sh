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

[[ -n ${DSV_ENV:-} && -n ${TF_VAR_home_ip:-} ]] || die "run this through infra/scripts/dsv-env.sh"
vault=kv-dsv-$DSV_ENV
ip=$TF_VAR_home_ip

az_login
if [[ -z $(az keyvault list --query "[?name=='$vault'].name" -o tsv) ]]; then
  echo "dsv-kv-allow-home-ip: $vault doesn't exist yet; 10-infra creates it"
  exit 0
fi
rules=$(az keyvault show -n "$vault" --query 'properties.networkAcls.ipRules[].value' -o tsv) \
  || die "can't read the firewall rules of $vault"
if grep -qxF -e "$ip" -e "$ip/32" <<<"$rules"; then
  echo "dsv-kv-allow-home-ip: $vault already allows $ip"
  exit 0
fi
az keyvault network-rule add -n "$vault" --ip-address "$ip/32" -o none \
  || die "can't add $ip to the $vault firewall"
echo "dsv-kv-allow-home-ip: $vault now allows $ip; 10-infra removes the old address"
