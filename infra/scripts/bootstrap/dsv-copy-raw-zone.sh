#!/usr/bin/env bash
# Copies the raw zone (the CSV history) from an old storage account into an
# env's empty raw zone, so the env's first deploy loads the full history
# instead of only today's Toronto Open Data file.
#
# Usage, signed in as dsv-admin01 (Owner), once, after make dsv-infra and
# before the env's first make deploy-dsv-app:
#   infra/scripts/bootstrap/dsv-copy-raw-zone.sh <env> <subscription-id> <source-account>
#
# Both accounts must be in <subscription-id> and allow your IP. For the copy,
# you get Storage Blob Data Reader on the source container and Storage Blob
# Data Contributor on the env's container; the script removes the ones it
# added when it exits. It refuses an env whose raw zone already has blobs.
# See docs/how-to/iac/cut-over-prod01.md.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../lib.sh"

# The raw zone container (container_name in infra/terraform/dsv/10-infra).
CONTAINER=dinesafe

usage() {
  echo "usage: dsv-copy-raw-zone.sh <env> <subscription-id> <source-account>" >&2
  exit 2
}

# ---------------------------------------------------------------------------
# Access
# ---------------------------------------------------------------------------

# Gives you role $1 on scope $2 until the script exits, unless you have it.
grant_for_this_run() {
  local role=$1 scope=$2 id
  if has_role "$ME" "$scope" "$role"; then
    info "you already have $role on $scope"
    return
  fi
  id=$(az role assignment create --assignee-object-id "$ME" --assignee-principal-type User \
    --role "$role" --scope "$scope" --query id -o tsv)
  on_exit "az role assignment delete --ids '$id' && info 'removed your $role' || warn \"couldn't remove your $role. Run: az role assignment delete --ids '$id'\""
  info "gave you $role on $scope for this run"
}

# ---------------------------------------------------------------------------
# Blobs
# ---------------------------------------------------------------------------

# Uploads every file in directory $2 to account $1's container.
upload_dir() {
  az storage blob upload-batch --auth-mode login --account-name "$1" -d "$CONTAINER" \
    -s "$2" -o none
}

# Prints the number of blobs in account $1's container.
count_blobs() {
  az storage blob list --auth-mode login --account-name "$1" -c "$CONTAINER" \
    --num-results '*' --query 'length(@)' -o tsv 2>/dev/null
}

# Prints the blob count of account $1 once you can read it. New role
# assignments can take a few minutes to apply, so it retries for 5 minutes.
wait_for_access() {
  local try count
  for try in {1..10}; do
    if count=$(count_blobs "$1"); then
      echo "$count"
      return
    fi
    error "waiting for access to $1 ($try/10)"
    sleep 30
  done
  die "can't list blobs in $1. Check its firewall allows your IP, then rerun"
}

# upload-batch copies only the blobs' content, not their metadata. The
# pipeline needs each recent file's source_last_modified
# (src/dsv-pipeline/data.py), so copy it from account $1 to account $2.
# Files the pipeline uploaded have it as Source_Last_Modified, because Python
# capitalizes header names. --query is case-sensitive, so it looks for both.
copy_source_dates() {
  local src=$1 dest=$2 listing name value
  local date='metadata.source_last_modified || metadata.Source_Last_Modified'
  listing=$(az storage blob list --auth-mode login --account-name "$src" -c "$CONTAINER" \
    --prefix recent/ --include m --num-results '*' \
    --query "[?$date].[name, $date]" -o tsv)
  while IFS=$'\t' read -r name value; do
    [[ -n $name ]] || continue
    # az gives some values a special meaning, so pass on only a date.
    [[ $name =~ ^recent/[0-9TZ]+/Dinesafe\.csv$ && $value =~ ^[0-9][0-9T:.+Z-]*$ ]] \
      || die "a file in $src has a bad name or source_last_modified: $name. Fix it there, empty the new raw zone, then rerun"
    az storage blob metadata update --auth-mode login --account-name "$dest" -c "$CONTAINER" \
      -n "$name" --metadata "source_last_modified=$value" -o none
  done <<<"$listing"
}

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

main() {
  local env_name=${1:-} src=${3:-}
  SUB=${2:-}
  [[ $env_name =~ ^(stg|prod)[0-9]{2}$ && $SUB =~ $GUID && $src =~ ^[a-z0-9]{3,24}$ ]] || usage

  # The env's names, built like Terraform's (rg-<name>, st<name without dashes>).
  load_naming "$env_name"
  export DSV_ENV=$env_name
  local name dest src_id dest_id src_count dest_count dir markers
  name=$(dsv_name)
  dest=st${name//-/}
  [[ $src != "$dest" ]] || die "the source is the env's own account, $dest"

  # Only a user can assign roles here; the Terraform SP can't.
  require_az_user
  ME=$(az ad signed-in-user show --query id -o tsv)
  az account set --subscription "$SUB"

  src_id=$(az storage account list --subscription "$SUB" --query "[?name=='$src'].id | [0]" -o tsv)
  [[ -n $src_id ]] || die "no storage account $src in subscription $SUB"
  dest_id=$(az storage account show --subscription "$SUB" -g "rg-$name" -n "$dest" --query id -o tsv) \
    || die "no storage account $dest in rg-$name. Run make dsv-infra env=$env_name first"

  grant_for_this_run "Storage Blob Data Reader" "$src_id/blobServices/default/containers/$CONTAINER"
  grant_for_this_run "Storage Blob Data Contributor" "$dest_id/blobServices/default/containers/$CONTAINER"

  src_count=$(wait_for_access "$src")
  dest_count=$(wait_for_access "$dest")
  [[ $dest_count == 0 ]] || die "$dest already has $dest_count blobs. It copies only into an empty raw zone. If an earlier copy stopped halfway, empty it first (Troubleshooting in docs/how-to/iac/cut-over-prod01.md)"
  [[ $src_count -gt 0 ]] || die "$src has no blobs to copy"

  # Copies through this machine: simple, and the raw zone is under 1 GB.
  dir=$(mktemp -d)
  on_exit "rm -rf '$dir'"
  info "downloading $src_count blobs from $src"
  az storage blob download-batch --auth-mode login --account-name "$src" -s "$CONTAINER" \
    -d "$dir" -o none
  # The pipeline trusts a historical folder once it has _SUCCESS, so those
  # files go up last: an interrupted copy never looks complete.
  markers=$(mktemp -d)
  on_exit "rm -rf '$markers'"
  (cd "$dir" && find . -name _SUCCESS -exec cp --parents -t "$markers" {} \; -delete)
  info "uploading them to $dest"
  upload_dir "$dest" "$dir"
  info "copying each recent file's source_last_modified"
  copy_source_dates "$src" "$dest"
  upload_dir "$dest" "$markers"

  dest_count=$(count_blobs "$dest")
  [[ $dest_count == "$src_count" ]] || die "$dest has $dest_count blobs, expected $src_count. Check it, then rerun"
  info "copied $src_count blobs from $src to $dest"
}

main "$@"
