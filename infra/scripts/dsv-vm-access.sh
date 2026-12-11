#!/usr/bin/env bash
# Sets up, or removes, SSH from this machine to one env's VMs.
#
# Usage, through dsv-env.sh:
#   infra/scripts/dsv-env.sh stg02 infra/scripts/dsv-vm-access.sh add|remove|none
#
#   add     For each VM tagged app=dsv and env=<env> in rg-dsv-<env>-cac-001, reads
#           its SSH host key through the Azure API (az vm run-command), so
#           the key is checked, not trusted on first use. Writes the keys to
#           ~/.config/dsv/<env>.known_hosts, and a Host entry per VM to
#           ~/.ssh/config.d/dsv-<env>, so `ssh vm-dsv-<env>-cac-001` works. Both
#           files are rewritten whole, so a rebuilt VM's new key and IP
#           replace the old ones.
#   remove  Deletes both files.
#   none    Fails if the env still has VMs. make destroy-dsv-infra runs this
#           first, so it stops before destroying anything the VMs use.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

usage() {
  echo "usage: dsv-vm-access.sh add|remove|none" >&2
  exit 2
}

# ---------------------------------------------------------------------------
# Azure
# ---------------------------------------------------------------------------

# Prints the name, public IP, and admin user of each of the env's VMs in
# resource group $1, one VM per line. A VM with no public IP gets "null", not
# "", which read would skip, taking the user as the IP.
list_vms() {
  az vm list -d -g "$1" \
    --query "[?tags.app=='dsv' && tags.env=='$DSV_ENV'].{name:name, ip:publicIps, user:osProfile.adminUsername}" \
    -o json | jq -r '.[] | "\(.name) \((.ip | select(. != "")) // "null") \(.user)"'
}

# Prints the ed25519 SSH host key of VM $2 in resource group $1, read
# through the Azure API.
fetch_host_key() {
  local rg=$1 name=$2 answer key
  # cloud-init makes the host keys on first boot. Wait for it to finish.
  answer=$(az vm run-command invoke -g "$rg" -n "$name" --command-id RunShellScript \
    --scripts 'cloud-init status --wait >/dev/null 2>&1; cat /etc/ssh/ssh_host_ed25519_key.pub' \
    --query 'value[0].message' -o tsv) \
    || die "can't run a command on $name through the Azure API"
  key=$(grep -m 1 -oE '^ssh-ed25519 [A-Za-z0-9+/]+=*' <<<"$answer") \
    || die "$name didn't return an ed25519 host key. It answered: $answer"
  printf '%s\n' "$key"
}

# ---------------------------------------------------------------------------
# SSH files
# ---------------------------------------------------------------------------

# Prints the ssh_config Host entry for VM $1 at IP $2, signing in as $3.
ssh_host_entry() {
  local name=$1 ip=$2 user=$3
  cat <<EOF

Host $name
  HostName $ip
  User $user
  IdentityFile $DSV_SSH_KEY
  IdentitiesOnly yes
  HostKeyAlias $name
  UserKnownHostsFile $DSV_KNOWN_HOSTS
  StrictHostKeyChecking yes
EOF
}

# Warns if ~/.ssh/config doesn't include ~/.ssh/config.d/*, where the Host
# entries go.
check_ssh_include() {
  # ssh keywords ignore case, and a relative Include is relative to ~/.ssh.
  if ! grep -qsiE '^[[:space:]]*Include[[:space:]]+(~/\.ssh/)?config\.d/\*' "$HOME/.ssh/config"; then
    warn "add this line at the top of ~/.ssh/config: Include ~/.ssh/config.d/*"
  fi
}

# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

# remove: deletes SSH config file $1 and the known_hosts file.
remove_access() {
  rm -f "$1" "$DSV_KNOWN_HOSTS"
  info "removed SSH access to $DSV_ENV"
}

# none: dies if resource group $1 still has the env's VMs.
require_no_vms() {
  local rg=$1 exists vms
  # A failed az call must stop the destroy, not read as "no group".
  exists=$(az group exists -n "$rg") || die "can't check whether $rg exists"
  [[ $exists == true ]] || return 0
  vms=$(list_vms "$rg")
  [[ -z $vms ]] || die "$DSV_ENV still has VMs (${vms%% *}). Run make destroy-dsv-vms env=$DSV_ENV first."
}

# add: writes known_hosts and SSH config file $2 for the VMs in resource
# group $1. Both are built in temp files, then moved into place.
add_access() {
  local rg=$1 ssh_config=$2 vms hosts_tmp config_tmp name ip user key names=()
  require_dsv_env DSV_SSH_KEY

  vms=$(list_vms "$rg")
  [[ -n $vms ]] || die "no VMs tagged app=dsv env=$DSV_ENV in $rg. Run make dsv-vms env=$DSV_ENV"

  umask 077
  mkdir -p "$(dirname "$DSV_KNOWN_HOSTS")" "$(dirname "$ssh_config")"
  hosts_tmp=$(mktemp "$DSV_KNOWN_HOSTS.XXXXXX")
  config_tmp=$(mktemp "$ssh_config.XXXXXX")
  on_exit "rm -f $(printf '%q ' "$hosts_tmp" "$config_tmp")"
  echo "# Written by infra/scripts/dsv-vm-access.sh. Don't edit; rerun make dsv-vms env=$DSV_ENV." >"$config_tmp"

  # fd 3, so az can't swallow the list from stdin.
  while read -r name ip user <&3; do
    [[ -n $ip && $ip != null ]] || die "$name has no public IP"
    key=$(fetch_host_key "$rg" "$name")
    echo "$name $key" >>"$hosts_tmp"
    ssh_host_entry "$name" "$ip" "$user" >>"$config_tmp"
    names+=("$name")
  done 3<<<"$vms"

  mv "$hosts_tmp" "$DSV_KNOWN_HOSTS"
  mv "$config_tmp" "$ssh_config"
  info "ssh ${names[*]} works now, checked against the host keys Azure reported"
  check_ssh_include
}

main() {
  local action=${1:-}
  case $action in add | remove | none) ;; *) usage ;; esac
  require_dsv_env DSV_ENV DSV_KNOWN_HOSTS

  local rg
  rg=rg-$(dsv_name)
  local ssh_config=$HOME/.ssh/config.d/dsv-$DSV_ENV

  case $action in
    remove)
      remove_access "$ssh_config"
      ;;
    none)
      az_login
      require_no_vms "$rg"
      ;;
    add)
      az_login
      add_access "$rg" "$ssh_config"
      ;;
  esac
}

main "$@"
