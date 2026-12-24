#!/usr/bin/env bash
# Points the env's GitHub Environment at its Azure login for the VM power
# workflow (.github/workflows/vm-power.yml): creates the GitHub Environment
# named after the env if there's none, then sets AZURE_CLIENT_ID, AZURE_TENANT_ID and
# AZURE_SUBSCRIPTION_ID on it as secrets.
#
# Usage, through dsv-env.sh (make dsv-infra runs it after 10-infra):
#   infra/scripts/dsv-env.sh stg02 infra/scripts/dsv-gh-vm-power-vars.sh
#
# 10-infra makes a new app (new client ID) on every rebuild, so this runs on
# every make dsv-infra. None of these values are secrets; they are stored as
# GitHub secrets only so the public Actions logs mask them. Needs gh logged in
# with admin rights on the repo.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

# Prints the client ID of the env's VM power app, made by 10-infra.
vm_power_client_id() {
  local app client_id
  app=app-$(dsv_name)-gh-vm-power
  client_id=$(az ad app list --display-name "$app" --query "[0].appId" -o tsv)
  [[ -n $client_id ]] || die "no app named $app. Apply 10-infra first (make dsv-infra env=$DSV_ENV)."
  printf '%s\n' "$client_id"
}

# Creates the env's GitHub Environment if there's none. Never sends a PUT for
# one that exists: a PUT without settings could clear its reviewers. For prod,
# dies unless the Environment has required reviewers, the only approval step
# before vm-power.yml logs in to prod.
ensure_github_environment() {
  local path="repos/{owner}/{repo}/environments/$DSV_ENV" reviewer_rules
  local count_rules='[.protection_rules[]? | select(.type == "required_reviewers")] | length'
  if ! reviewer_rules=$(gh api "$path" --jq "$count_rules" 2>&1); then
    [[ $reviewer_rules == *"HTTP 404"* ]] \
      || die "can't read GitHub Environment $DSV_ENV (is gh logged in?): $reviewer_rules"
    gh api -X PUT "$path" >/dev/null || die "can't create GitHub Environment $DSV_ENV"
    reviewer_rules=0
  fi
  if [[ $(env_type_of "$DSV_ENV") == prod && $reviewer_rules == 0 ]]; then
    die "GitHub Environment $DSV_ENV has no required reviewers. Turn on Required reviewers in the repo's Settings > Environments > $DSV_ENV, then rerun."
  fi
}

main() {
  require_dsv_env DSV_ENV ARM_TENANT_ID ARM_SUBSCRIPTION_ID
  local client_id

  az_login
  client_id=$(vm_power_client_id)

  ensure_github_environment
  gh secret set AZURE_CLIENT_ID --env "$DSV_ENV" --body "$client_id"
  gh secret set AZURE_TENANT_ID --env "$DSV_ENV" --body "$ARM_TENANT_ID"
  gh secret set AZURE_SUBSCRIPTION_ID --env "$DSV_ENV" --body "$ARM_SUBSCRIPTION_ID"
  info "GitHub Environment $DSV_ENV now logs in as $client_id"
}

main "$@"
