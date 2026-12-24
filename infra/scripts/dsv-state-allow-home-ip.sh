#!/usr/bin/env bash
# Lets your current home IP (TF_VAR_home_ip) through the firewall of the env's
# Terraform state storage account, and removes every other one.
#
# Usage, through dsv-env.sh (the make targets run it before Terraform):
#   infra/scripts/dsv-env.sh stg02 infra/scripts/dsv-state-allow-home-ip.sh
#
# After your IP changes, Terraform can't even read its state. This updates the
# firewall through the control plane, which the firewall doesn't cover.
# infra/scripts/bootstrap/dsv-tf-state.sh turns the firewall on.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

# Prints the value of $2 in backend file $1.
backend_value() {
  local value
  value=$(sed -n "s/^ *$2 *= *\"\(.*\)\".*/\1/p" "$1")
  [[ -n $value ]] || die "$2 is missing from $1"
  printf '%s\n' "$value"
}

# Waits until the container $2 in state account $1 can be listed. A new
# firewall rule can take a minute to apply.
wait_for_access() {
  local try
  for try in {1..10}; do
    if az storage blob list --auth-mode login --account-name "$1" -c "$2" \
      --num-results 1 -o none 2>/dev/null; then
      return
    fi
    info "waiting for $1 to let this machine in ($try/10)"
    sleep 15
  done
  die "can't read $1. Check TF_VAR_home_ip is this machine's public IP"
}

main() {
  require_dsv_env DSV_ENV TF_VAR_home_ip
  local backend=$REPO_DIR/infra/terraform/dsv/envs/$DSV_ENV/backend.hcl
  [[ -f $backend ]] || die "$backend is missing. See infra/terraform/dsv/envs/backend.hcl.example."
  # dsv-env.sh sets it (checked above).
  # shellcheck disable=SC2154
  local ip=$TF_VAR_home_ip
  local rg account container action allowed old
  rg=$(backend_value "$backend" resource_group_name)
  account=$(backend_value "$backend" storage_account_name)
  container=$(backend_value "$backend" container_name)

  az_login
  action=$(az storage account show -g "$rg" -n "$account" --query networkRuleSet.defaultAction -o tsv) \
    || die "can't read the firewall of $account"
  if [[ $action != Deny ]]; then
    warn "$account takes connections from any address. Rerun infra/scripts/bootstrap/dsv-tf-state.sh to turn its firewall on"
    return
  fi
  allowed=$(az storage account network-rule list -g "$rg" --account-name "$account" \
    --query 'ipRules[].ipAddressOrRange' -o tsv) \
    || die "can't read the firewall rules of $account"
  if grep -qxF "$ip" <<<"$allowed"; then
    info "$account already allows $ip"
  else
    az storage account network-rule add -g "$rg" --account-name "$account" --ip-address "$ip" -o none \
      || die "can't add $ip to the $account firewall"
    wait_for_access "$account" "$container"
    info "$account now allows $ip"
  fi
  # Even if $ip was already allowed: an earlier run may have stopped before this.
  for old in $allowed; do
    [[ $old != "$ip" ]] || continue
    az storage account network-rule remove -g "$rg" --account-name "$account" --ip-address "$old" -o none
    info "removed $old from the $account firewall"
  done
}

main "$@"
