#!/usr/bin/env bash
# Loads one DineSafeViz environment's configuration, variables, and secrets,
# then passes them to the command you give it: another .sh script, or a
# tool like terraform, az, or ansible.
#
# Usage: infra/scripts/dsv-env.sh stg02|stg01|prod01 <command> [args...]
# Example: infra/scripts/dsv-env.sh stg02 infra/scripts/dsv-tf.sh 10-infra plan
#   loads stg02's settings, then runs dsv-tf.sh with them.
#
# What it does, in order:
#   1. Loads ~/.config/dsv/<env>.env (or $DSV_CONFIG_DIR/<env>.env). It holds
#      the Terraform service principal's secret and the Cloudflare API token,
#      so it must be mode 600. In CI the same variables come from the
#      environment, and the file can be absent.
#   2. Checks that every REQUIRED value is set and looks right.
#   3. Sets the extra variables the tools need, worked out from those values
#      (env name, SSH public key, Ansible's names for the Azure login, a
#      private az config dir).
#   4. Runs <command> with all of it.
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
  for var in "${REQUIRED[@]}"; do
    [[ -n ${!var:-} ]] || missing+=("$var")
  done
  ((${#missing[@]} == 0)) || die "missing from $file (or the environment): ${missing[*]}"

  # The settings file, or the environment, set these (checked above).
  # shellcheck disable=SC2154
  [[ $TF_VAR_home_ip =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] \
    || die "TF_VAR_home_ip must be one IPv4 address, like 203.0.113.7, with no /mask"
  [[ -f $DSV_SSH_KEY && -f $DSV_SSH_KEY.pub ]] \
    || die "DSV_SSH_KEY must name a private key with its .pub next to it: $DSV_SSH_KEY"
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
  set_extra_vars "$env_name" "$config_dir"
  exec "$@"
}

main "$@"
