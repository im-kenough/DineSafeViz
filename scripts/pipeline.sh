#!/usr/bin/env bash
# Runs the data pipeline: Toronto Open Data -> Blob raw zone -> Postgres.
#
# Usage: scripts/pipeline.sh stg|prod|stgNN|prodNN run|ingest|load [--force] [--historical]
#        scripts/pipeline.sh dev load [--force]
#
#   ingest  Toronto Open Data -> Blob, only if Toronto has newer data
#   load    Blob -> Postgres, only if the newest file isn't loaded yet.
#           Applies the database migrations first (load and run).
#           Never contacts Toronto Open Data.
#   run     ingest, load, then fail if the newest data is over 10 days old
#   --force ingest: download even if Toronto's data isn't newer.
#           load: reload the newest file even if it's loaded.
#
# On the VM, gets a token for Azure Storage (and nothing else) from IMDS as
# the VM's managed identity. On dev, gets it from your az login (dsv-ops-stg01,
# Blob Data Reader on stg), and can only load. The account comes from
# deploy/<env>.env. The token reaches the container as a mode-600 file,
# never as an argument or environment variable, and is deleted on exit.
# Needs the .env that scripts/deploy.sh writes (via fetch-secrets.sh): on a
# fresh VM, deploy or run fetch-secrets.sh first.
#
# Exit codes: 0 ok, 1 error, 2 usage.
set -euo pipefail

usage() {
  echo "usage: pipeline.sh stg|prod|stgNN|prodNN run|ingest|load [--force] [--historical] | pipeline.sh dev load [--force]" >&2
  exit 2
}

source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

env_name=${1:-}
command=${2:-}
env_type=$(env_type_of "$env_name") || usage
case "$env_type:$command" in
  stg:run | stg:ingest | stg:load | prod:run | prod:ingest | prod:load | dev:load) ;;
  *) usage ;;
esac
shift 2
flags=()
for arg in "$@"; do
  case $arg in
    --force) flags+=(--force) ;;
    --historical) [[ $command != load ]] || usage; flags+=(--historical) ;;
    *) usage ;;
  esac
done

cd "$REPO_DIR"

settings=deploy/$env_name.env
require_settings "$settings" "$env_name"
account=$(require_setting "$settings" DSV_STORAGE_ACCOUNT)
[[ $account =~ ^[a-z0-9]{3,24}$ ]] \
  || die "DSV_STORAGE_ACCOUNT in $settings isn't a valid storage account name: '$account'"

# Compose reads the secrets, and on the VMs the image tag, from .env. Without
# it every DSV_* variable is blank and dsv-db exits on its empty password.
# dev gets the token from your az login and builds the image from the working
# tree; the VMs get it from IMDS and run the image that deploy.sh pulled.
if [[ $env_name == dev ]]; then
  [[ -f .env ]] || die ".env is missing. Run scripts/deploy.sh dev first."
  token=$(az account get-access-token --resource https://storage.azure.com/ \
    --query accessToken -o tsv) \
    || die "can't get a storage token. Run az login as dsv-ops-stg01 first."
  build=(--build)
else
  # deploy.sh's image tags: prod vX.Y.Z is X.Y.Z, stg main is sha-<commit:0:7>.
  fix="Deploy first (scripts/deploy.sh $env_name), or write it without deploying: DSV_VERSION=<image tag, e.g. 0.5.0 or sha-abc1234> scripts/fetch-secrets.sh $env_name"
  [[ -f .env ]] || die ".env is missing. $fix"
  [[ -n $(setting .env DSV_VERSION) ]] \
    || die ".env has no DSV_VERSION, so Compose can't pick the image. $fix"
  token=$(imds_token https%3A%2F%2Fstorage.azure.com%2F)
  build=()
fi
[[ -n $token && $token != null ]] || die "got an empty storage token"

# Runs however the script ends, also when systemd or Ctrl-C stops it. Docker
# keeps a container running when that happens, so remove it here: a leftover load
# would keep the load lock, and later loads would wait for it.
container=dsv-pipeline-run-$$
clean_up() {
  rm -rf "$token_dir"
  docker rm -f "$container" >/dev/null 2>&1 || true # already gone after a normal run
}
token_dir=$(mktemp -d)
trap clean_up EXIT
(umask 077 && printf '%s' "$token" >"$token_dir/token")

# Loads need the current schema and dinesafe_migrator's grants and password,
# which a new volume doesn't have yet. ingest never touches the DB.
if [[ $command != ingest ]]; then
  set_up_db \
    || die "the database migrations or passwords failed. Is the stack running? (scripts/deploy.sh $env_name)"
fi

# Runs as you: the image's nonroot user (UID 65532) can't read the mode-600
# token file you own. Not exec: the EXIT trap cleans up.
# --no-deps: without it, Compose recreates dsv-db if the Compose files or .env
# changed since the last deploy, while the app still runs with the old ones.
docker compose --profile pipeline run --rm --name "$container" --no-deps "${build[@]}" \
  --user "$(id -u):$(id -g)" \
  -v "$token_dir/token:/run/secrets/storage-token:ro" \
  -e "DSV_STORAGE_ACCOUNT=$account" \
  dsv-pipeline "$command" "${flags[@]}" || exit 1
