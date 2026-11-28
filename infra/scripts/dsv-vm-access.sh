#!/usr/bin/env bash
# Sets up, or removes, SSH from this machine to one env's VMs.
#
# Usage, through dsv-env.sh:
#   infra/scripts/dsv-env.sh stg02 infra/scripts/dsv-vm-access.sh add|remove|none
#
#   add     For each VM tagged app=dsv and env=<env> in rg-dsv-<env>, reads
#           its SSH host key through the Azure API (az vm run-command), so
#           the key is checked, not trusted on first use. Writes the keys to
#           ~/.config/dsv/<env>.known_hosts, and a Host entry per VM to
#           ~/.ssh/config.d/dsv-<env>, so `ssh vm01-dsv-<env>` works. Both
#           files are rewritten whole, so a rebuilt VM's new key and IP
#           replace the old ones.
#   remove  Deletes both files.
#   none    Fails if the env still has VMs. make destroy-dsv-infra runs this
#           first, so it stops before destroying anything the VMs use.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

action=${1:-}
case $action in
  add | remove | none) ;;
  *)
    echo "usage: dsv-vm-access.sh add|remove|none" >&2
    exit 2
    ;;
esac
[[ -n ${DSV_ENV:-} && -n ${DSV_KNOWN_HOSTS:-} ]] || die "run this through infra/scripts/dsv-env.sh"

rg=rg-dsv-$DSV_ENV
ssh_config=$HOME/.ssh/config.d/dsv-$DSV_ENV

if [[ $action == remove ]]; then
  rm -f "$ssh_config" "$DSV_KNOWN_HOSTS"
  echo "dsv-vm-access: removed SSH access to $DSV_ENV"
  exit 0
fi

az_login

# Prints the name, public IP, and admin user of each of the env's VMs, one VM
# per line.
list_vms() {
  az vm list -d -g "$rg" \
    --query "[?tags.app=='dsv' && tags.env=='$DSV_ENV'].{name:name, ip:publicIps, user:osProfile.adminUsername}" \
    -o json | jq -r '.[] | "\(.name) \(.ip) \(.user)"'
}

if [[ $action == none ]]; then
  [[ $(az group exists -n "$rg") == true ]] || exit 0
  vms=$(list_vms)
  [[ -z $vms ]] || die "$DSV_ENV still has VMs (${vms%% *}). Run make destroy-dsv-vms env=$DSV_ENV first."
  exit 0
fi

vms=$(list_vms)
[[ -n $vms ]] || die "no VMs tagged app=dsv env=$DSV_ENV in $rg. Run make dsv-vms env=$DSV_ENV"

umask 077
mkdir -p "$(dirname "$DSV_KNOWN_HOSTS")" "$(dirname "$ssh_config")"
hosts_tmp=$(mktemp "$DSV_KNOWN_HOSTS.XXXXXX")
config_tmp=$(mktemp "$ssh_config.XXXXXX")
on_exit "rm -f $(printf '%q ' "$hosts_tmp" "$config_tmp")"
echo "# Written by infra/scripts/dsv-vm-access.sh. Don't edit; rerun make dsv-vms env=$DSV_ENV." >"$config_tmp"

names=()
# fd 3, so az can't swallow the list from stdin.
while read -r name ip user <&3; do
  [[ -n $ip && $ip != null ]] || die "$name has no public IP"
  # cloud-init makes the host keys on first boot. Wait for it to finish.
  answer=$(az vm run-command invoke -g "$rg" -n "$name" --command-id RunShellScript \
    --scripts 'cloud-init status --wait >/dev/null 2>&1; cat /etc/ssh/ssh_host_ed25519_key.pub' \
    --query 'value[0].message' -o tsv) \
    || die "can't run a command on $name through the Azure API"
  key=$(grep -m 1 -oE '^ssh-ed25519 [A-Za-z0-9+/]+=*' <<<"$answer") \
    || die "$name didn't return an ed25519 host key. It answered: $answer"
  echo "$name $key" >>"$hosts_tmp"
  cat >>"$config_tmp" <<EOF

Host $name
  HostName $ip
  User $user
  IdentityFile $DSV_SSH_KEY
  IdentitiesOnly yes
  HostKeyAlias $name
  UserKnownHostsFile $DSV_KNOWN_HOSTS
  StrictHostKeyChecking yes
EOF
  names+=("$name")
done 3<<<"$vms"

mv "$hosts_tmp" "$DSV_KNOWN_HOSTS"
mv "$config_tmp" "$ssh_config"
echo "dsv-vm-access: ssh ${names[*]} works now, checked against the host keys Azure reported"
if ! grep -qsE '^[[:space:]]*Include[[:space:]]+~/\.ssh/config\.d/\*' "$HOME/.ssh/config"; then
  echo "dsv-vm-access: add this line at the top of ~/.ssh/config: Include ~/.ssh/config.d/*" >&2
fi
