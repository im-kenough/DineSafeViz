#!/usr/bin/env bash
# Prints the state of an environment's Azure resources for scripts/piv.sh, one
# key=value line each. A value az can't read is left empty, with az's error on
# stderr. It only reads.
#
# Usage: infra/scripts/dsv-env.sh <env> scripts/piv-azure.sh <VM name>
# A script of its own, so the settings' secrets stay in this process and never
# reach the ssh, curl and browser tests that piv.sh runs.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../infra/scripts/lib.sh"

# Prints "$1=" and what the az command in the other arguments prints.
report() {
  local key=$1 value
  shift
  value=$(az "$@" -o tsv) || value=""
  echo "$key=$value"
}

main() {
  local vm=$1 name rg vm_id
  require_dsv_env ARM_SUBSCRIPTION_ID
  name=$(dsv_name)
  rg=rg-$name
  vm_id=/subscriptions/$ARM_SUBSCRIPTION_ID/resourceGroups/$rg/providers/Microsoft.Compute/virtualMachines/$vm

  az_login
  report power vm get-instance-view -g "$rg" -n "$vm" \
    --query "instanceView.statuses[?starts_with(code, 'PowerState/')].displayStatus | [0]"
  report provisioning vm get-instance-view -g "$rg" -n "$vm" --query provisioningState
  report health rest --method get --query properties.availabilityState \
    --url "$vm_id/providers/Microsoft.ResourceHealth/availabilityStatuses/current?api-version=2026-07-01"
  report key_vault keyvault show -g "$rg" -n "kv-$name" --query properties.provisioningState
  report storage storage account show -g "$rg" -n "st${name//-/}" --query provisioningState
}

main "$@"
