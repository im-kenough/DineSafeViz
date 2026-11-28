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
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

usage() {
  echo "usage: dsv-tf.sh 10-infra|15-cloudflare|20-vms plan|apply|destroy" >&2
  exit 2
}

stack=${1:-}
action=${2:-}
case $stack in 10-infra | 15-cloudflare | 20-vms) ;; *) usage ;; esac
case $action in plan | apply | destroy) ;; *) usage ;; esac
[[ -n ${DSV_ENV:-} ]] || die "run this through infra/scripts/dsv-env.sh"

dsv=$INFRA_REPO/infra/terraform/dsv
backend=$dsv/envs/$DSV_ENV/backend.hcl
vars=$dsv/envs/$DSV_ENV/$stack.tfvars
[[ -f $backend ]] \
  || die "$backend is missing. Copy $dsv/envs/backend.hcl.example there and fill it in."
[[ -f $vars ]] || die "$vars is missing"

export TF_DATA_DIR=${XDG_CACHE_HOME:-$HOME/.cache}/dsv/tf/$DSV_ENV/$stack
mkdir -p "$TF_DATA_DIR"
tf() { terraform -chdir="$dsv/$stack" "$@"; }

tf init -input=false -reconfigure \
  -backend-config="$backend" -backend-config="key=dsv/$DSV_ENV/$stack.tfstate" >&2

plan=$TF_DATA_DIR/plan.tfplan
trap 'rm -f "$plan"' EXIT
flags=(-input=false -detailed-exitcode -var-file="$vars" -out="$plan")
if [[ $action == destroy ]]; then
  flags+=(-destroy)
fi
rc=0
tf plan "${flags[@]}" || rc=$?
case $rc in
  0)
    echo "dsv-tf: $stack in $DSV_ENV is up to date"
    exit 0
    ;;
  2) ;;
  *) exit 1 ;;
esac
if [[ $action == plan ]]; then
  exit 0
fi

if [[ ${AUTO_APPROVE:-} != 1 ]]; then
  answer=""
  read -r -p "dsv-tf: $action $stack in $DSV_ENV with this plan? Type yes: " answer || true
  [[ $answer == yes ]] || die "nothing applied"
fi
tf apply -input=false "$plan"
