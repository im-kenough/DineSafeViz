#!/usr/bin/env bash
# Gives the Terraform service principal its roles on one subscription.
#
# Usage, signed in as dsv-admin01 (Owner), once per subscription:
#   infra/scripts/bootstrap/dsv-tf-sp-roles.sh <subscription-id> <sp-app-id>
#
# dsv Terraform Contributor, a custom role that is Contributor without
# storage account listKeys and regeneratekey (both return the keys), so the
# storage keys stay out of Terraform state.
# It replaces any Contributor assignment the SP had before.
# Plus Role Based Access Control Administrator with a condition:
# the SP can add and remove assignments of only the roles in ALLOWED_ROLES,
# the ones 10-infra assigns, and only for groups and service principals
# (ALLOWED_PRINCIPAL_TYPES), never a user. It can't make itself or anyone
# else Owner.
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

# Who the SP may assign those roles to: 10-infra assigns them only to the
# operator group and to managed identities (service principals).
ALLOWED_PRINCIPAL_TYPES="'Group', 'ServicePrincipal'"

# The custom role that replaces Contributor, and the actions it takes away.
TF_ROLE="dsv Terraform Contributor"
LIST_KEYS="Microsoft.Storage/storageAccounts/listKeys/action"
REGENERATE_KEY="Microsoft.Storage/storageAccounts/regeneratekey/action"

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
# only the role definition IDs in $1, and only for ALLOWED_PRINCIPAL_TYPES.
rbac_admin_condition() {
  local list=$1 types=$ALLOWED_PRINCIPAL_TYPES
  printf '%s\n' "((!(ActionMatches{'Microsoft.Authorization/roleAssignments/write'})) OR (@Request[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {$list} AND @Request[Microsoft.Authorization/roleAssignments:PrincipalType] ForAnyOfAnyValues:StringEqualsIgnoreCase {$types})) AND ((!(ActionMatches{'Microsoft.Authorization/roleAssignments/delete'})) OR (@Resource[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {$list} AND @Resource[Microsoft.Authorization/roleAssignments:PrincipalType] ForAnyOfAnyValues:StringEqualsIgnoreCase {$types}))"
}

# Prints the assignable scopes of the existing TF_ROLE as a JSON list, or []
# if it doesn't exist yet. A custom role name is unique in the whole tenant,
# so every subscription shares one TF_ROLE. It looks in every subscription
# you can see, since a role is only listed where it can be assigned.
tf_role_scopes() {
  local sub
  for sub in $(az account list --query '[].id' -o tsv); do
    az role definition list --name "$TF_ROLE" --scope "/subscriptions/$sub" \
      --query '[0].assignableScopes' -o json
  done | jq -s 'map(select(. != null)) | (.[0] // [])'
}

# Creates or updates TF_ROLE so it can be assigned at scope $1 as well as
# where it already could: Contributor's NotActions, read at run time, plus
# LIST_KEYS and REGENERATE_KEY. Updating on every run keeps the NotActions in sync.
ensure_tf_role() {
  local scope=$1 not_actions scopes
  not_actions=$(az role definition list --name Contributor --query '[0].permissions[0].notActions' -o json)
  scopes=$(tf_role_scopes)
  ROLE_FILE=$(mktemp)
  trap 'rm -f "$ROLE_FILE"' EXIT
  jq -n --arg name "$TF_ROLE" --arg scope "$scope" --arg listkeys "$LIST_KEYS" --arg regen "$REGENERATE_KEY" \
    --argjson not "$not_actions" --argjson scopes "$scopes" '{
      Name: $name,
      Description: "Contributor without storage account listKeys or regeneratekey.",
      Actions: ["*"],
      NotActions: ($not + [$listkeys, $regen]),
      AssignableScopes: (if ($scopes | index($scope)) then $scopes else $scopes + [$scope] end)
    }' > "$ROLE_FILE"
  if [[ $scopes != "[]" ]]; then
    az role definition update --role-definition "@$ROLE_FILE" -o none
    info "updated $TF_ROLE (if the next assign fails, wait a minute and rerun)"
  else
    az role definition create --role-definition "@$ROLE_FILE" -o none
    info "created $TF_ROLE (if the next assign fails, wait a minute and rerun)"
  fi
}

# Succeeds if SP object $1 has role $3 at scope $2.
has_role() {
  [[ -n $(az role assignment list --assignee "$1" --role "$3" --scope "$2" --query '[0].id' -o tsv) ]]
}

# Assigns role $3 to SP object $1 at scope $2, with any extra az arguments,
# unless the SP already has it there.
assign() {
  local sp=$1 scope=$2 role=$3
  shift 3
  if has_role "$sp" "$scope" "$role"; then
    info "already has $role"
    return
  fi
  az role assignment create --assignee-object-id "$sp" --assignee-principal-type ServicePrincipal \
    --role "$role" --scope "$scope" "$@" -o none
  info "assigned $role"
}

# Removes Contributor from SP object $1 at scope $2, if it has it.
remove_contributor() {
  if has_role "$1" "$2" Contributor; then
    az role assignment delete --assignee "$1" --role Contributor --scope "$2"
    info "removed Contributor"
  fi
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

  ensure_tf_role "$scope"
  assign "$sp" "$scope" "$TF_ROLE"
  assign "$sp" "$scope" "Role Based Access Control Administrator" \
    --condition "$condition" --condition-version 2.0
  remove_contributor "$sp" "$scope"
  show_assignments "$sp" "$scope"
}

main "$@"
