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

[[ -n ${DSV_ENV:-} ]] || die "run this through infra/scripts/dsv-env.sh"
tunnel=tunnel-dsv-$DSV_ENV
vault=kv-dsv-$DSV_ENV
# dsv-env.sh checked that TF_VAR_cloudflare_account_id is set.
# shellcheck disable=SC2154
api=https://api.cloudflare.com/client/v4/accounts/$TF_VAR_cloudflare_account_id/cfd_tunnel

# Prints the body of a Cloudflare API GET of URL $1, or dies with its errors.
cf_get() {
  local body
  if ! body=$(curl -sS --fail-with-body --max-time 30 \
      -H @<(printf 'Authorization: Bearer %s\n' "$CLOUDFLARE_API_TOKEN") "$1"); then
    die "the Cloudflare API refused: $(jq -r '[.errors[]?.message] | join("; ")' <<<"$body" 2>/dev/null)"
  fi
  printf '%s\n' "$body"
}

ids=$(cf_get "$api?name=$tunnel&is_deleted=false" | jq -r '.result[].id')
[[ -n $ids && $ids != *$'\n'* ]] \
  || die "expected one Cloudflare tunnel named $tunnel, found: ${ids:-none}. Apply 15-cloudflare first (make dsv-infra env=$DSV_ENV)."
token=$(cf_get "$api/$ids/token" | jq -r '.result // empty')
[[ -n $token ]] || die "Cloudflare returned no token for $tunnel"

az_login
current=$(az keyvault secret show --vault-name "$vault" -n dsv-tunnel-token \
  --query value -o tsv 2>/dev/null) || current=""
if [[ $current == "$token" ]]; then
  echo "dsv-put-tunnel-token: $vault already has $tunnel's token"
  exit 0
fi
az keyvault secret set --vault-name "$vault" -n dsv-tunnel-token \
  --value @<(printf '%s' "$token") -o none \
  || die "can't write dsv-tunnel-token to $vault"
echo "dsv-put-tunnel-token: stored $tunnel's token in $vault"
