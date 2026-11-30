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
source "$(dirname "${BASH_SOURCE[0]}")/../lib.sh"

# The roles the SP may assign and unassign.
ALLOWED_ROLES=(
  "Key Vault Secrets User"
  "Key Vault Secrets Officer"
  "Storage Blob Data Contributor"
  "Storage Blob Data Reader"
  "Virtual Machine Contributor"
)

GUID='^[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}$'

usage() {
  echo "usage: dsv-tf-sp-roles.sh <subscription-id> <sp-app-id>" >&2
  exit 2
}

# Prints the object ID of the service principal with app ID $1.
sp_object_id() {
  local sp
  sp=$(az ad sp show --id "$1" --query id -o tsv) && [[ -n $sp ]] \
    || die "no service principal with app ID $1"
  printf '%s\n' "$sp"
}

# Prints the ALLOWED_ROLES' definition IDs, comma separated.
allowed_role_ids() {
  local role id ids=() list
  for role in "${ALLOWED_ROLES[@]}"; do
    id=$(az role definition list --name "$role" --query '[0].name' -o tsv) && [[ -n $id ]] \
      || die "can't find the role definition for $role"
    ids+=("$id")
  done
  list=$(printf '%s, ' "${ids[@]}")
  printf '%s\n' "${list%, }"
}

# Prints the ABAC condition that lets the SP write and delete assignments of
# only the role definition IDs in $1.
rbac_admin_condition() {
  local list=$1
  printf '%s\n' "((!(ActionMatches{'Microsoft.Authorization/roleAssignments/write'})) OR (@Request[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {$list})) AND ((!(ActionMatches{'Microsoft.Authorization/roleAssignments/delete'})) OR (@Resource[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {$list}))"
}

# Assigns role $3 to SP object $1 at scope $2, with any extra az arguments,
# unless the SP already has it there.
assign() {
  local sp=$1 scope=$2 role=$3
  shift 3
  if [[ -n $(az role assignment list --assignee "$sp" --role "$role" --scope "$scope" --query '[0].id' -o tsv) ]]; then
    info "already has $role"
    return
  fi
  az role assignment create --assignee-object-id "$sp" --assignee-principal-type ServicePrincipal \
    --role "$role" --scope "$scope" "$@" -o none
  info "assigned $role"
}

# Prints SP object $1's role assignments at scope $2, for you to check.
show_assignments() {
  az role assignment list --assignee "$1" --scope "$2" \
    --query "[].{role:roleDefinitionName, condition:condition}" -o table
}

main() {
  local sub=${1:-} app=${2:-}
  [[ $sub =~ $GUID && $app =~ $GUID ]] || usage
  local scope=/subscriptions/$sub
  local sp role_ids condition

  sp=$(sp_object_id "$app")
  role_ids=$(allowed_role_ids)
  condition=$(rbac_admin_condition "$role_ids")

  assign "$sp" "$scope" Contributor
  assign "$sp" "$scope" "Role Based Access Control Administrator" \
    --condition "$condition" --condition-version 2.0
  show_assignments "$sp" "$scope"
}

main "$@"
