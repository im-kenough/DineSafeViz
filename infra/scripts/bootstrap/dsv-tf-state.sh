#!/usr/bin/env bash
# Creates one env's Terraform state storage, the env's "iac" workload: a
# resource group no stack manages, a locked-down storage account, and the
# tfstate container.
#
# Usage, signed in as dsv-admin01 (Owner), once per env:
#   infra/scripts/bootstrap/dsv-tf-state.sh <env> <subscription-id> [sp-app-id]
#
# Safe to rerun: it reuses the env's storage account if one exists, and
# skips role assignments that are already there. Pass sp-app-id to give the
# env's Terraform service principal data access; leave it out if the SP
# doesn't exist yet, and rerun with it later.
#
# What it makes (see docs/how-to/terraform-state/create-state-storage.md):
#   rg-iac-<env>-<region>-<instance> resource group, with a CanNotDelete lock
#   stiac<env><region><instance>     storage account: no shared keys, no
#                                    public blobs, TLS 1.2, versioning and
#                                    14-day soft delete
#   tfstate                          blob container
# Names follow docs/ref/naming/naming-convention.md (CAF). The location,
# region code and instance come from infra/terraform/dsv/envs/<env>/naming.conf.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../lib.sh"

CONTAINER="tfstate"
DATA_ROLE="Storage Blob Data Contributor"

usage() {
  echo "usage: dsv-tf-state.sh <env> <subscription-id> [sp-app-id]" >&2
  exit 2
}

# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

# Succeeds if storage account $2 exists in RG $1.
storage_account_exists() {
  az storage account show --subscription "$SUB" -g "$1" -n "$2" -o none 2>/dev/null
}

# Creates storage account $2 in RG $1, locked down.
create_storage_account() {
  az storage account create --subscription "$SUB" -g "$1" -n "$2" \
    -l "$DSV_LOCATION" --sku Standard_LRS --kind StorageV2 \
    --tags app=dsv workload=iac env="$ENV_NAME" managed_by=dsv-tf-state.sh \
    --allow-blob-public-access false \
    --allow-shared-key-access false \
    --min-tls-version TLS1_2 -o none
  info "created storage account $2"
}

# Turns on versioning and soft delete on storage account $2 in RG $1, so an
# older state file can be recovered.
enable_recovery() {
  az storage account blob-service-properties update --subscription "$SUB" \
    -g "$1" --account-name "$2" \
    --enable-versioning true \
    --enable-delete-retention true --delete-retention-days 14 -o none
  info "versioning and 14-day soft delete on"
}

# Creates the container in storage account $1. New role assignments can
# take a few minutes to apply, so it retries for up to 5 minutes.
create_container() {
  local try
  for try in {1..10}; do
    if az storage container create --account-name "$1" -n "$CONTAINER" \
      --auth-mode login -o none 2>/dev/null; then
      info "container $CONTAINER is ready"
      return
    fi
    info "waiting for the data role to apply ($try/10)"
    sleep 30
  done
  die "can't create container $CONTAINER in $1. Check the role assignments and rerun"
}

# ---------------------------------------------------------------------------
# Access
# ---------------------------------------------------------------------------

# Gives principal $1, of type $2 (User or ServicePrincipal), DATA_ROLE on
# scope $3, unless it already has it.
grant_data_role() {
  if [[ -n $(az role assignment list --assignee "$1" --role "$DATA_ROLE" --scope "$3" \
    --query '[0].id' -o tsv) ]]; then
    info "$2 $1 already has $DATA_ROLE"
    return
  fi
  az role assignment create --assignee-object-id "$1" --assignee-principal-type "$2" \
    --role "$DATA_ROLE" --scope "$3" -o none
  info "gave $2 $1 $DATA_ROLE"
}

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

main() {
  local env_name=${1:-} app=${3:-}
  SUB=${2:-}
  ENV_NAME=$env_name
  [[ $env_name =~ ^(stg|prod)[0-9]{2}$ && $SUB =~ $GUID ]] || usage
  [[ -z $app || $app =~ $GUID ]] || usage

  # The env's location, region code and instance (DSV_* variables).
  local naming=$REPO_DIR/infra/terraform/dsv/envs/$env_name/naming.conf
  [[ -f $naming ]] || die "$naming is missing. Copy another env's naming.conf and edit it."
  # shellcheck source=/dev/null
  source "$naming"

  local rg="rg-iac-${env_name}-${DSV_REGION_CODE}-${DSV_INSTANCE}"
  local sa="stiac${env_name}${DSV_REGION_CODE}${DSV_INSTANCE}"
  local me sa_id sp

  # Only a user can assign roles here; the Terraform SP can't set up its own access.
  [[ $(az account show --query user.type -o tsv) == user ]] \
    || die "sign in as dsv-admin01, not a service principal"
  me=$(az ad signed-in-user show --query id -o tsv)

  az group create --subscription "$SUB" -n "$rg" -l "$DSV_LOCATION" \
    --tags app=dsv workload=iac env="$env_name" managed_by=dsv-tf-state.sh -o none
  info "resource group $rg is ready"

  if storage_account_exists "$rg" "$sa"; then
    info "reusing storage account $sa"
  else
    create_storage_account "$rg" "$sa"
  fi
  enable_recovery "$rg" "$sa"

  sa_id=$(az storage account show --subscription "$SUB" -g "$rg" -n "$sa" --query id -o tsv)
  grant_data_role "$me" User "$sa_id"
  if [[ -n $app ]]; then
    sp=$(az ad sp show --id "$app" --query id -o tsv) && [[ -n $sp ]] \
      || die "no service principal with app ID $app"
    grant_data_role "$sp" ServicePrincipal "$sa_id"
  else
    warn "no sp-app-id given: rerun with it once the Terraform SP exists"
  fi

  create_container "$sa"

  az lock create --name lock-tfstate --lock-type CanNotDelete \
    --resource-group "$rg" --subscription "$SUB" -o none
  info "CanNotDelete lock on $rg"

  echo
  echo "Put this in infra/terraform/dsv/envs/${env_name}/backend.hcl:"
  echo "resource_group_name  = \"$rg\""
  echo "storage_account_name = \"$sa\""
  echo "container_name       = \"$CONTAINER\""
}

main "$@"
