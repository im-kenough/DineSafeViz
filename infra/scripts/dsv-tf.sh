#!/usr/bin/env bash
# Runs one Terraform stack for one environment.
#
# Usage, through dsv-env.sh (which sets DSV_ENV and the logins):
#   infra/scripts/dsv-env.sh stg02 infra/scripts/dsv-tf.sh <stack> plan|apply|destroy
# Stacks: 10-infra, 15-cloudflare, 20-vms (infra/terraform/dsv/<stack>).
#
# State is the blob dsv/<env>/<stack>.tfstate in the storage account that
# infra/terraform/dsv/envs/<env>/backend.hcl names. Each env and stack has its
# own Terraform data dir under ~/.cache/dsv/tf, so env=stg01 never picks up
# stg02's backend. apply and destroy save a plan, show it, wait for "yes"
# (AUTO_APPROVE=1 skips the question, for CI), then apply exactly that plan.
# A plan with no changes applies nothing and asks nothing.
# pull prints the stack's state as JSON and changes nothing
# (infra/scripts/dsv-state-check.sh uses it). The state holds secrets, so
# send pull's output to a file, never to a terminal or a CI log.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

# The Terraform root: one directory per stack, and envs/ for their settings.
DSV_TF_ROOT=$REPO_DIR/infra/terraform/dsv

# terraform plan -detailed-exitcode results.
PLAN_NO_CHANGES=0
PLAN_HAS_CHANGES=2

usage() {
  echo "usage: dsv-tf.sh 10-infra|15-cloudflare|20-vms plan|apply|destroy|pull" >&2
  exit 2
}

# Dies with usage unless $1 is a stack and $2 an action.
check_args() {
  case ${1:-} in 10-infra | 15-cloudflare | 20-vms) ;; *) usage ;; esac
  case ${2:-} in plan | apply | destroy | pull) ;; *) usage ;; esac
}

# Runs terraform in stack $1's directory, with the rest of the arguments.
tf() {
  local stack=$1
  shift
  terraform -chdir="$DSV_TF_ROOT/$stack" "$@"
}

# Initialises stack $1 against its state blob, as backend file $2 says.
tf_init() {
  local stack=$1 backend=$2
  tf "$stack" init -input=false -reconfigure \
    -backend-config="$backend" -backend-config="key=dsv/$DSV_ENV/$stack.tfstate" >&2
}

# Saves a plan of action $2 for stack $1 to file $4, using var file $3.
# 20-vms also gets backend file $5 as a var file: it reads 10-infra's state.
# Returns terraform's -detailed-exitcode result; exits 1 if the plan failed.
tf_plan() {
  local stack=$1 action=$2 vars=$3 plan=$4 backend=$5 rc=0
  local flags=(-input=false -detailed-exitcode -var-file="$vars" -out="$plan")
  if [[ $stack == 20-vms ]]; then
    flags+=(-var-file="$backend")
  fi
  if [[ $action == destroy ]]; then
    flags+=(-destroy)
  fi

  tf "$stack" plan "${flags[@]}" || rc=$?
  case $rc in
    "$PLAN_NO_CHANGES" | "$PLAN_HAS_CHANGES") return "$rc" ;;
    *) exit 1 ;;
  esac
}

# Asks before action $1 on stack $2, unless AUTO_APPROVE=1. Dies unless the
# answer is yes.
confirm() {
  local action=$1 stack=$2 answer=""
  [[ ${AUTO_APPROVE:-} == 1 ]] && return
  read -r -p "dsv-tf: $action $stack in $DSV_ENV with this plan? Type yes: " answer || true
  [[ $answer == yes ]] || die "nothing applied"
}

main() {
  check_args "$@"
  local stack=$1 action=$2
  require_dsv_env DSV_ENV

  local backend=$DSV_TF_ROOT/envs/$DSV_ENV/backend.hcl
  local vars=$DSV_TF_ROOT/envs/$DSV_ENV/$stack.tfvars
  [[ -f $backend ]] \
    || die "$backend is missing. Copy $DSV_TF_ROOT/envs/backend.hcl.example there and fill it in."
  [[ -f $vars ]] || die "$vars is missing"

  # The saved plan holds variable and state values in plain text, so only
  # you can read it and its directory.
  umask 077
  export TF_DATA_DIR=${XDG_CACHE_HOME:-$HOME/.cache}/dsv/tf/$DSV_ENV/$stack
  mkdir -p "$TF_DATA_DIR"
  # A new file for each run, so a second run can't replace the plan you said yes to.
  local plan
  plan=$(mktemp "$TF_DATA_DIR/plan.XXXXXX")
  on_exit "rm -f $(printf '%q' "$plan")"

  tf_init "$stack" "$backend"
  if [[ $action == pull ]]; then
    tf "$stack" state pull
    return
  fi
  local rc=0
  tf_plan "$stack" "$action" "$vars" "$plan" "$backend" || rc=$?
  if ((rc == PLAN_NO_CHANGES)); then
    info "$stack in $DSV_ENV is up to date"
    return
  fi
  [[ $action != plan ]] || return 0

  confirm "$action" "$stack"
  tf "$stack" apply -input=false "$plan"
}

main "$@"
