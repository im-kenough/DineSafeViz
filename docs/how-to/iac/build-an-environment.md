# Build a DineSafeViz environment

This guide shows you how to build a DineSafeViz environment from nothing with
three `make` targets. `make dsv-infra` builds the Azure resources and the
Cloudflare tunnel. `make dsv-vms` builds the VMs and sets them up with
Ansible. `make deploy-dsv-app` deploys the app. Every environment runs the
same steps; only its settings differ. The examples use `stg02`. For another
environment, change `stg02` in every command.

## Before you begin

You do these steps once per environment. They create the logins and the
local settings files that the `make` targets read. None of these files go
into git.

1. Sign in as `dsv-admin01` (`az login`), and give the Terraform service
   principal its roles on the environment's subscription:

   ```bash
   infra/scripts/bootstrap/dsv-tf-sp-roles.sh <subscription-id> <sp-app-id>
   ```

   The script gives the service principal Contributor, plus Role Based Access
   Control Administrator limited to the roles that `10-infra` assigns. The
   service principal also needs Storage Blob Data Contributor on the
   environment's state storage account. For that step, see
   [Create Azure storage for Terraform state](../terraform-state/create-state-storage.md).

2. In the Cloudflare dashboard, create an API token with these permissions,
   limited to your account and the `dinesafeviz.com` zone:
   - **Account** > **Cloudflare Tunnel** > **Edit**
   - **Zone** > **DNS** > **Edit**
   - **Zone** > **Zone** > **Read**

3. Create the environment's SSH key:

   ```bash
   ssh-keygen -t ed25519 -f ~/.ssh/dsv-stg02_ed25519 -C dsv-stg02
   ```

4. Create the settings file, then fill it in:

   ```bash
   install -D -m 600 infra/scripts/dsv.env-example ~/.config/dsv/stg02.env
   ```

   To find the operator group's object ID, run
   `az ad group show -g sg-dsv-stg01-operators --query id -o tsv`. To find
   your public IP address, run `curl -s https://api.ipify.org`. Keep the
   single quotes around each value.

5. Create the backend file, then fill in the state resource group, storage
   account, and container:

   ```bash
   cp infra/terraform/dsv/envs/backend.hcl.example infra/terraform/dsv/envs/stg02/backend.hcl
   ```

6. Add this line at the top of `~/.ssh/config`, so `ssh vm01-dsv-stg02`
   works after the build:

   ```text
   Include ~/.ssh/config.d/*
   ```

7. Install Ansible and its collections in `infra/.venv`:

   ```bash
   make dsv-tools
   ```

To check your settings without printing any secret, run
`infra/scripts/dsv-env.sh stg02 true && echo settings-ok`.

## Build the environment

Run the three targets in order. Each Terraform step shows its plan and asks
you to type `yes` before it changes anything. A step with nothing to change
asks nothing.

1. Build the Azure resources and the Cloudflare tunnel:

   ```bash
   make dsv-infra env=stg02
   ```

   It ends with `dsv-put-tunnel-token: stored tunnel-dsv-stg02's token in
   kv-dsv-stg02`.

2. Build the VMs and set them up:

   ```bash
   make dsv-vms env=stg02
   ```

   It reads each VM's SSH host key through the Azure API, then runs the
   `vm-setup.yml` playbook. After it finishes, `ssh vm01-dsv-stg02` works
   with no host key prompt.

3. Deploy the app:

   ```bash
   make deploy-dsv-app env=stg02
   ```

   On a new environment's first deploy, the raw data zone is empty, so the
   playbook runs the data pipeline once and then deploys again. After it
   finishes, `https://stg02.dinesafeviz.com/` loads.

## Change something

To change an environment, edit its settings, then run the same target
again. Terraform settings are in `infra/terraform/dsv/envs/stg02/`. Ansible
settings are in `infra/ansible/dsv/inventories/stg02/group_vars/all.yml`.

To preview a change to one stack, run:

```bash
make dsv-plan env=stg02 stack=10-infra
```

When your home IP address changes, SSH, Key Vault, and Storage stop letting
you in. Update `TF_VAR_home_ip` in `~/.config/dsv/stg02.env`, then run
`make dsv-infra env=stg02`. One run updates the SSH rule and both firewalls.

## Rotate a password

Terraform writes each app password once, and never stores it. To write a new
random value, raise that password's number in `secret_versions` in
`infra/terraform/dsv/envs/stg02/10-infra.tfvars`, then run
`make dsv-infra env=stg02`:

```hcl
secret_versions = { "dsv-db-password" = 2 }
```

Postgres keeps the old password until the database is rebuilt. On `stg02`,
rebuild the VM after you rotate a database password.

## Tear it down

Destroy the VMs first, then the rest:

```bash
make destroy-dsv-vms env=stg02
make destroy-dsv-infra env=stg02
```

`make destroy-dsv-infra` refuses to run while the environment still has VMs.
`make destroy-dsv-vms` also removes the environment's SSH entry and known
host keys from this machine.

## Troubleshooting

This table lists the problems you're most likely to hit and how to fix them.

| Symptom | Fix |
| --- | --- |
| 403 when Terraform writes a Key Vault secret on the first apply | A new role assignment wasn't ready yet. Run the same target again. |
| `VaultAlreadyExists`, or the vault name is in use | A soft-deleted vault holds the name. Run `az keyvault list-deleted`, then `az keyvault purge -n kv-dsv-stg02`. |
| `StorageAccountAlreadyTaken` | Storage account names are global. Change the name. |
| SSH or Key Vault times out after your IP address changed | Update `TF_VAR_home_ip` and run `make dsv-infra env=stg02`. |
| The maintenance configuration rejects `maintenance_start` | The date is in the past. Set it to the next Saturday in `10-infra.tfvars`. |

## Next steps

To learn how the Terraform state backend works, see
[Configure the Terraform azurerm backend](../terraform-state/configure-backend.md).
