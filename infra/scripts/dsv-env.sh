#!/usr/bin/env bash
# Loads one DineSafeViz environment's configuration, variables, and secrets,
# then passes them to the command you give it: another .sh script, or a
# tool like terraform, az, or ansible.
#
# Usage: infra/scripts/dsv-env.sh stg02|stg01|prod01 <command> [args...]
# Example: infra/scripts/dsv-env.sh stg02 infra/scripts/dsv-tf.sh 10-infra plan
#   loads stg02's settings, then runs dsv-tf.sh with them.
#
# It writes nothing and leaves nothing behind. The variables live only in
# <command>'s process: when it ends, they're gone, and your shell never
# had them. Anything that changes (Azure, Cloudflare, ~/.ssh) is changed by
# <command>, not by this script.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

# Values the settings file, or the environment, must set.
REQUIRED=(
  ARM_TENANT_ID ARM_SUBSCRIPTION_ID ARM_CLIENT_ID ARM_CLIENT_SECRET
  CLOUDFLARE_API_TOKEN TF_VAR_cloudflare_account_id
  TF_VAR_home_ip TF_VAR_operator_group_object_id DSV_SSH_KEY
)

usage() {
  echo "usage: dsv-env.sh stg02|stg01|prod01 <command> [args...]" >&2
  exit 2
}

# Loads settings file $1 into the environment, if it exists. Dies if other
# users can read it.
load_settings() {
  local file=$1 mode
  [[ -f $file ]] || return 0

  mode=$(stat -c %a "$file")
  [[ $mode == 600 ]] || die "$file is mode $mode, and it holds secrets. Run: chmod 600 $file"

  set -a
  # shellcheck source=/dev/null
  source "$file"
  set +a
}

# Dies unless every REQUIRED value is set and well formed. $1 names the
# settings file, for the error message.
check_settings() {
  local file=$1 var missing=()
  local octet='(25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])'
  for var in "${REQUIRED[@]}"; do
    [[ -n ${!var:-} ]] || missing+=("$var")
  done
  ((${#missing[@]} == 0)) || die "missing from $file (or the environment): ${missing[*]}"

  # The settings file, or the environment, set these (checked above).
  # shellcheck disable=SC2154
  [[ $TF_VAR_home_ip =~ ^($octet\.){3}$octet$ ]] \
    || die "TF_VAR_home_ip must be one IPv4 address, like 203.0.113.7, with no /mask"
  [[ -f $DSV_SSH_KEY && -f $DSV_SSH_KEY.pub ]] \
    || die "DSV_SSH_KEY must name a private key with its .pub next to it: $DSV_SSH_KEY"
}

# Loads env $1's committed CAF name parts from
# infra/terraform/dsv/envs/<env>/naming.conf, and hands them to Terraform as
# TF_VAR_*. dsv_name in lib.sh builds resource names from the same values.
load_naming() {
  local env_name=$1
  local file=$REPO_DIR/infra/terraform/dsv/envs/$env_name/naming.conf
  [[ -f $file ]] || die "$file is missing. Copy another env's naming.conf and edit it."

  set -a
  # shellcheck source=/dev/null
  source "$file"
  set +a
  export TF_VAR_workload=$DSV_WORKLOAD TF_VAR_location=$DSV_LOCATION
  export TF_VAR_region_code=$DSV_REGION_CODE TF_VAR_instance=$DSV_INSTANCE
}

# Sets and exports the variables worked out from the settings, for env $1
# with config dir $2. Exported, so <command> and everything it runs see them.
set_extra_vars() {
  local env_name=$1 config_dir=$2

  export DSV_ENV=$env_name
  export DSV_CONFIG_DIR=$config_dir
  export DSV_KNOWN_HOSTS=$config_dir/$env_name.known_hosts
  export TF_VAR_env=$env_name
  TF_VAR_admin_ssh_public_key=$(<"$DSV_SSH_KEY.pub")
  export TF_VAR_admin_ssh_public_key

  # The Ansible azure_rm inventory reads the same login under these names.
  export AZURE_CLIENT_ID=$ARM_CLIENT_ID AZURE_SECRET=$ARM_CLIENT_SECRET
  export AZURE_TENANT=$ARM_TENANT_ID AZURE_SUBSCRIPTION_ID=$ARM_SUBSCRIPTION_ID

  # az runs as the service principal in a config dir of its own, so it never
  # touches your personal az login.
  export AZURE_CONFIG_DIR=$config_dir/az/$env_name
}

main() {
  local env_name=${1:-}
  [[ $env_name =~ ^(stg|prod)[0-9]{2}$ && $# -ge 2 ]] || usage
  shift

  local config_dir=${DSV_CONFIG_DIR:-$HOME/.config/dsv}
  local settings=$config_dir/$env_name.env

  load_settings "$settings"
  check_settings "$settings"
  load_naming "$env_name"
  set_extra_vars "$env_name" "$config_dir"
  exec "$@"
}

main "$@"
