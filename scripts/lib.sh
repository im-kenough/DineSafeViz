# shellcheck shell=bash
# Helpers shared by the scripts in this directory. infra/scripts/lib.sh
# sources it too, for the message helpers.

# The repo root (this file's parent's parent), however the script was called.
REPO_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

# The calling script's name without .sh, like deploy. Every message starts
# with it.
SCRIPT_NAME=${0##*/}
SCRIPT_NAME=${SCRIPT_NAME%.sh}

# Prints "<script name>: $*" to stdout.
info() {
  echo "$SCRIPT_NAME: $*"
}

# Prints "<script name>: $*" to stderr.
error() {
  echo "$SCRIPT_NAME: $*" >&2
}

# Prints "<script name>: warning: $*" to stderr.
warn() {
  error "warning: $*"
}

# Prints "<script name>: $*" to stderr and exits 1.
die() {
  error "$@"
  exit 1
}

# Prints the GHCR digest of image $1 at tag $2, or dies if it isn't published.
image_digest() {
  local image=ghcr.io/im-kenough/$1:$2 digest
  digest=$(docker buildx imagetools inspect --format '{{.Manifest.Digest}}' "$image" 2>/dev/null) \
    || die "$image isn't published. Wait for the CI workflow (ci.yml) to finish, then rerun."
  [[ $digest =~ ^sha256:[0-9a-f]{64}$ ]] \
    || die "$image returned no valid digest: '$digest'"
  printf '%s\n' "$digest"
}

# Prints the value of $2 in env file $1. Last assignment wins, as it does when
# compose reads .env.
setting() {
  sed -n "s/^$2=//p" "$1" | tail -n 1
}

# Prints secret $1 from .env, without the single quotes fetch-secrets.sh adds.
env_secret() {
  local value
  value=$(require_setting "$REPO_DIR/.env" "$1") || exit 1
  value=${value#"'"}
  printf '%s\n' "${value%"'"}"
}

# Prints the value of $2 in env file $1, or dies if it's missing or empty.
require_setting() {
  local value
  value=$(setting "$1" "$2")
  [[ -n $value ]] || die "$2 is missing from $1"
  printf '%s\n' "$value"
}

# Dies unless the settings file $1 for environment $2 exists.
require_settings() {
  [[ -f $1 ]] \
    || die "$1 is missing. Copy deploy/$2.env-example to deploy/$2.env first."
}

# Runs psql as the database superuser inside the running dsv-db, reading the
# SQL from stdin. Any arguments are extra psql options. ON_ERROR_STOP makes a
# failed statement fail the call.
db_psql() {
  # shellcheck disable=SC2016 # $POSTGRES_* expand inside the container
  docker compose exec -T dsv-db sh -c \
    'psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" "$@"' psql "$@"
}

# Applies init.sql, then every migration in src/dsv-db/migrations/, in name
# order, as the database superuser inside the running dsv-db. Each one is
# idempotent, so rerunning them is a no-op. Returns 1 on the first failure.
#
# Each file runs as one transaction (-1), so a load alongside never sees a
# REVOKE without its GRANT, and a failure rolls the whole file back. The
# advisory lock ("DSV@M"; pipeline.py's LOAD_LOCK is a different key) makes
# a deploy and the pipeline timer take turns: concurrent GRANTs on one table
# fail with "tuple concurrently updated".
apply_migrations() {
  local migration
  for migration in "$REPO_DIR"/src/dsv-db/init.sql "$REPO_DIR"/src/dsv-db/migrations/*.sql; do
    db_psql -1 -c "SELECT pg_advisory_xact_lock(293455937613)" -f - <"$migration" \
      || return 1
  done
}

# Sets the database roles' passwords to the ones in dsv-db's environment, which
# Compose filled in from .env at the last deploy. Migrations create the roles
# without one, and Postgres never rereads them, so without this a password
# rotated in Key Vault never replaces the old one. Run it after
# apply_migrations. The script goes in on stdin: the image doesn't have it.
set_db_passwords() {
  docker compose exec -T dsv-db bash -s <"$REPO_DIR/src/dsv-db/set-passwords.sh"
}

# Brings dsv-db to the current schema and passwords, whether it's empty or
# already set up. Returns 1 on the first failure.
set_up_db() {
  apply_migrations && set_db_passwords
}

# Prints a token for resource $1 (URL-encoded) from IMDS, as the VM's managed
# identity.
imds_token() {
  curl -sS --fail-with-body --max-time 5 -H Metadata:true \
    "http://169.254.169.254/metadata/identity/oauth2/token?api-version=2018-02-01&resource=$1" \
    | jq -r .access_token \
    || die "can't get a token from IMDS. Run this on the Azure VM, with its managed identity attached."
}

# Prints secret $2 from Key Vault $1, using $3, a token from key_vault_token. The
# token goes in on stdin (-H @-), not as an argument, so it never shows in ps or
# /proc/<pid>/cmdline.
key_vault_secret() {
  local vault=$1 name=$2 token=$3 body reason
  if body=$(curl -sS --fail-with-body --max-time 10 -H @- \
      "https://$vault.vault.azure.net/secrets/$name?api-version=7.4" \
      <<<"Authorization: Bearer $token"); then
    jq -r .value <<<"$body"
  else
    reason=$(jq -r '.error.innererror.code // .error.code' <<<"$body" 2>/dev/null) \
      || reason="no response from the vault"
    die "can't read $name from $vault: $reason"
  fi
}

# Prints a token for Key Vault, as the VM's managed identity.
key_vault_token() {
  imds_token https%3A%2F%2Fvault.azure.net
}

# Prints the type of environment $1: dev, stg, or prod. Names are dev, stg,
# prod, or stg or prod plus two digits (stg02, prod01). Returns 1 for anything
# else.
env_type_of() {
  [[ $1 =~ ^(dev|stg|prod)$ || $1 =~ ^(stg|prod)[0-9]{2}$ ]] || return 1
  printf '%s\n' "${1%%[0-9]*}"
}
