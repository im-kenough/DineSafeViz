#!/usr/bin/env bash
# Copies the env's Cloudflare Tunnel token into its Key Vault as
# dsv-tunnel-token, where scripts/fetch-secrets.sh reads it.
#
# Usage, through dsv-env.sh (make dsv-infra runs it after 15-cloudflare):
#   infra/scripts/dsv-env.sh stg02 infra/scripts/dsv-put-tunnel-token.sh
#
# Terraform's token data source would put the token in state, so this script
# asks the Cloudflare API for it instead. The API token and the tunnel token
# reach curl and az through file descriptors, never a command line or a file.
# It writes a new secret version only when the token changed, so a rerun
# changes nothing.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

# The Key Vault secret that holds the tunnel token.
SECRET=dsv-tunnel-token

# Prints the body of a Cloudflare API GET of URL $1, or dies with its errors.
cf_get() {
  local body
  if ! body=$(curl -sS --fail-with-body --max-time 30 \
      -H @<(printf 'Authorization: Bearer %s\n' "$CLOUDFLARE_API_TOKEN") "$1"); then
    die "the Cloudflare API refused: $(jq -r '[.errors[]?.message] | join("; ")' <<<"$body" 2>/dev/null)"
  fi
  printf '%s\n' "$body"
}

# Prints the token of the one Cloudflare tunnel named $2, using tunnels API
# URL $1. Dies if there isn't exactly one.
fetch_tunnel_token() {
  local api=$1 tunnel=$2 ids token

  ids=$(cf_get "$api?name=$tunnel&is_deleted=false" | jq -r '.result[].id')
  [[ -n $ids && $ids != *$'\n'* ]] \
    || die "expected one Cloudflare tunnel named $tunnel, found: ${ids:-none}. Apply 15-cloudflare first (make dsv-infra env=$DSV_ENV)."

  token=$(cf_get "$api/$ids/token" | jq -r '.result // empty')
  [[ -n $token ]] || die "Cloudflare returned no token for $tunnel"
  printf '%s\n' "$token"
}

# Prints the token stored in Key Vault $1. Fails if there isn't one.
stored_token() {
  az keyvault secret show --vault-name "$1" -n "$SECRET" \
    --query value -o tsv 2>/dev/null
}

# Stores token $2 in Key Vault $1.
store_token() {
  local vault=$1 token=$2
  az keyvault secret set --vault-name "$vault" -n "$SECRET" \
    --value @<(printf '%s' "$token") -o none \
    || die "can't write $SECRET to $vault"
}

main() {
  require_dsv_env DSV_ENV
  local tunnel vault
  tunnel=tunnel-$(dsv_name)
  vault=kv-$(dsv_name)
  # dsv-env.sh checked that TF_VAR_cloudflare_account_id is set.
  # shellcheck disable=SC2154
  local api=https://api.cloudflare.com/client/v4/accounts/$TF_VAR_cloudflare_account_id/cfd_tunnel
  local token current

  token=$(fetch_tunnel_token "$api" "$tunnel")

  az_login
  current=$(stored_token "$vault") || current=""
  if [[ $current == "$token" ]]; then
    info "$vault already has $tunnel's token"
    return
  fi

  store_token "$vault" "$token"
  info "stored $tunnel's token in $vault"
}

main "$@"
