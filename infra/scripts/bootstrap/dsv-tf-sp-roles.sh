#!/usr/bin/env bash
# Gives the Terraform service principal its roles on one subscription.
#
# Usage, signed in as dsv-admin01 (Owner), once per subscription:
#   infra/scripts/bootstrap/dsv-tf-sp-roles.sh <subscription-id> <sp-app-id>
#
# Contributor, plus Role Based Access Control Administrator with a condition:
# the SP can add and remove assignments of only the roles in ALLOWED_ROLES,
# the ones 10-infra assigns. It can't make itself or anyone else Owner.
# A role the SP already has is skipped without comparing its condition, so
# the assignments are printed at the end for you to check.
set -euo pipefail

ALLOWED_ROLES=(
  "Key Vault Secrets User"
  "Key Vault Secrets Officer"
  "Storage Blob Data Contributor"
  "Storage Blob Data Reader"
  "Virtual Machine Contributor"
)

usage() {
  echo "usage: dsv-tf-sp-roles.sh <subscription-id> <sp-app-id>" >&2
  exit 2
}
die() {
  echo "dsv-tf-sp-roles: $*" >&2
  exit 1
}

sub=${1:-}
app=${2:-}
guid='^[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}$'
[[ $sub =~ $guid && $app =~ $guid ]] || usage
scope=/subscriptions/$sub

sp=$(az ad sp show --id "$app" --query id -o tsv) && [[ -n $sp ]] \
  || die "no service principal with app ID $app"

ids=()
for role in "${ALLOWED_ROLES[@]}"; do
  id=$(az role definition list --name "$role" --query '[0].name' -o tsv) && [[ -n $id ]] \
    || die "can't find the role definition for $role"
  ids+=("$id")
done
list=$(printf '%s, ' "${ids[@]}")
list=${list%, }
condition="((!(ActionMatches{'Microsoft.Authorization/roleAssignments/write'})) OR (@Request[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {$list})) AND ((!(ActionMatches{'Microsoft.Authorization/roleAssignments/delete'})) OR (@Resource[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {$list}))"

# Assigns role $1 at the subscription, with any extra az arguments, unless
# the SP already has it there.
assign() {
  local role=$1
  shift
  if [[ -n $(az role assignment list --assignee "$sp" --role "$role" --scope "$scope" --query '[0].id' -o tsv) ]]; then
    echo "dsv-tf-sp-roles: already has $role"
    return
  fi
  az role assignment create --assignee-object-id "$sp" --assignee-principal-type ServicePrincipal \
    --role "$role" --scope "$scope" "$@" -o none
  echo "dsv-tf-sp-roles: assigned $role"
}

assign Contributor
assign "Role Based Access Control Administrator" --condition "$condition" --condition-version 2.0
az role assignment list --assignee "$sp" --scope "$scope" \
  --query "[].{role:roleDefinitionName, condition:condition}" -o table
