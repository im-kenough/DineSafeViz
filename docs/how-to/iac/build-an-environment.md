# Build a DineSafeViz environment

This guide shows you how to build a DineSafeViz environment from nothing with
three `make` targets. `make dsv-infra` builds the Azure resources and the
Cloudflare tunnel. `make dsv-vms` builds the VMs and sets them up with
Ansible. `make deploy-dsv-app` deploys the app. Every environment runs the
same steps; only its settings differ. The examples use `stg01`. For another
environment, change `stg01` in every command.
stg02 is also the IaC e2e env: to build, test and destroy it in one go, use `make dsv-iac-e2e` ([how](../test/iac-e2e.md)).

<!-- prettier-ignore -->
> [!IMPORTANT]
> Run every command in this guide from the root of the project, the folder
> that holds the top-level `Makefile`. From any other folder, `make` fails
> with `No rule to make target`, and the `infra/...` paths aren't found.

## Before you begin

You do these steps once per environment. They create the logins and the
local settings files that the `make` targets read. None of these files go
into git.

1. Sign in as `dsv-admin01` (`az login`), and give the Terraform service
   principal its roles on the environment's subscription:

   ```bash
   infra/scripts/bootstrap/dsv-tf-sp-roles.sh <subscription-id> <sp-app-id>
   ```

   The script gives the service principal `dsv Terraform Contributor`, plus
   Role Based Access Control Administrator limited to the roles that
   `10-infra` assigns, and only to groups and service principals.
   `dsv Terraform Contributor` is Contributor without storage account
   listKeys and regeneratekey, so the storage keys stay out of Terraform state.
   The script removes any old Contributor assignment. It doesn't change the
   condition on an RBAC Administrator assignment that already exists: delete
   that assignment first, then rerun the script. The
   service principal also needs Storage Blob Data Contributor on the
   environment's state storage account. For that step, see
   [Create Azure storage for Terraform state](../terraform-state/create-state-storage.md).

2. Create a Cloudflare API token for Terraform. Follow these steps in the
   [Cloudflare dashboard](https://dash.cloudflare.com/profile/api-tokens):

   1. Go to **My Profile** > **API Tokens**, then select **Create Token**.
   2. Under **Custom token**, select **Get started**.
   3. In **Token name**, enter `dsv-stg01-terraform`.
   4. Under **Permissions**, add these three rows. Select **Add more** for
      each new row.

      | Type | Item | Permission |
      | --- | --- | --- |
      | **Account** | **Cloudflare Tunnel** | **Edit** |
      | **Zone** | **DNS** | **Edit** |
      | **Zone** | **Zone** | **Read** |

   5. Under **Account Resources**, select **Include**, then select your
      account.
   6. Under **Zone Resources**, select **Include** > **Specific zone** >
      `dinesafeviz.com`.
   7. Optional: under **Client IP Address Filtering**, limit the token to your
      public IP address. If you do, update the filter when your IP changes.
      This filter is separate from `TF_VAR_home_ip` in step 4, which is
      required.
   8. Select **Continue to summary**, check the permissions, then select
      **Create Token**.
   9. Copy the token now. Cloudflare shows it only once. You paste it into
      `CLOUDFLARE_API_TOKEN` in step 4.

   Cloudflare's dashboard shows **Edit**. The Terraform provider docs call the
   same permission **Write**.

3. Create the environment's SSH key:

   ```bash
   ssh-keygen -t ed25519 -f ~/.ssh/dsv-stg01_ed25519 -C dsv-stg01
   ```

4. Create the settings file, then fill it in. Every value is required. Keep
   the single quotes around each value.

   ```bash
   install -D -m 600 infra/scripts/dsv.env-example ~/.config/dsv/stg01.env
   ```

   - `TF_VAR_operator_group_object_id`: run
     `az ad group show -g sg-dsv-stg01-operators --query id -o tsv`.
   - `TF_VAR_cloudflare_account_id`: see
     [Find your Cloudflare account ID](https://developers.cloudflare.com/fundamentals/account/find-account-and-zone-ids/).
   - `DHI_USERNAME` and `DHI_TOKEN`: your Docker username and a read-only
     [access token](https://app.docker.com/settings/personal-access-tokens). The
     VMs pull images from `dhi.io` with them.
   - `TF_VAR_home_ip`: run `curl -s https://api.ipify.org`. Enter the address
     with no `/32`, for example `TF_VAR_home_ip='203.0.113.25'`.

   <!-- prettier-ignore -->
   > [!IMPORTANT]
   > `TF_VAR_home_ip` is required. Terraform lets only this address reach
   > SSH on the VMs, Key Vault, and Storage. If it's empty, the settings check
   > fails. It's a different setting from the optional IP filter on the
   > Cloudflare token in step 2.

5. Create the backend file, then fill in the state resource group, storage
   account, and container:

   ```bash
   cp infra/terraform/dsv/envs/backend.hcl.example infra/terraform/dsv/envs/stg01/backend.hcl
   ```

6. We'll set up a second ssh config directory to keep this project's files separate from the computer's main config
   Tell SSH to read the host entries that `make dsv-vms` writes, so
   `ssh vm-dsv-stg01-cac-001` works after the build. This is a line in a file,
   not a shell command. Follow these steps:

   1. Open the file: `nano ~/.ssh/config`. If the file doesn't exist, nano
      creates it.

   2. Copy this text to the top of the file (Ctrl+Shift+V). It MUST be on top, order matters:

      ```text
      Include ~/.ssh/config.d/*
      ```

   3. Save with **Ctrl+O**, then **Enter**. Exit with **Ctrl+X**.

   4. Create the folder and check the result:

      ```bash
      mkdir -p ~/.ssh/config.d
      head -1 ~/.ssh/config
      ```

      The output is `Include ~/.ssh/config.d/*`.

   The line must come first. SSH uses the first value it finds for each
   setting, so an `Include` lower in the file can be ignored.

7. Install Ansible and its collections in `infra/.venv`:

   ```bash
   make dsv-tools
   ```

To check your settings without printing any secret, run
`infra/scripts/dsv-env.sh stg01 true && echo settings-ok`.

## Build the environment

Run the steps in order. Each Terraform step shows its plan and asks
you to type `yes` before it changes anything. A step with nothing to change
asks nothing.

1. Build the Azure resources and the Cloudflare tunnel:

   ```bash
   make dsv-infra env=stg01
   ```

   It ends with `dsv-put-dhi-login: stored dsv-dhi-token in
   kv-dsv-stg01-cac-001`. It also sets the stg01 GitHub Environment's Azure login
   variables for the VM power workflow, so `gh` must be logged in.

2. Build the VMs and set them up:

   ```bash
   make dsv-vms env=stg01
   ```

   It reads each VM's SSH host key through the Azure API, then runs the
   `vm-setup.yml` playbook. After it finishes, `ssh vm-dsv-stg01-cac-001` works
   with no host key prompt.

3. Deploy the app:

   ```bash
   make deploy-dsv-app env=stg01
   ```

   On a new environment's first deploy, the raw data zone is empty, so the
   playbook runs the data pipeline once and then deploys again.

4. Check that everything works:

   ```bash
   scripts/piv.sh stg01
   ```

   It ends with `result: PASS`. If a check fails, see
   [Verify an environment](../test/verify-an-environment.md#fix-common-fails).

## Change something

To change an environment, edit its settings, then run the same target
again. Terraform settings are in `infra/terraform/dsv/envs/stg01/`; the
resource name parts (workload, region, instance) are in `naming.conf` there
([naming convention](../../ref/naming/naming-convention.md#where-each-env-sets-it)).
Ansible settings are in `infra/ansible/dsv/inventories/stg01/group_vars/all.yml`.

To preview a change to one stack, run:

```bash
make dsv-plan env=stg01 stack=10-infra
```

A deploy doesn't install the systemd units in `deploy/systemd` or the VM settings
in `infra/ansible`. After one of those changes, deploy the app, then run
`make dsv-vms env=stg01`. If `dsv-imds-block.service` changed, that restarts
Docker, so the site goes down briefly.

When your home IP address changes, SSH, Key Vault, Storage, and the Terraform
state stop letting you in. Update `TF_VAR_home_ip` in `~/.config/dsv/stg01.env`, then run
`make dsv-infra env=stg01`. One run updates the SSH rule and all three firewalls.

## Rotate a password

Terraform writes each app password once, and never stores it. To write a new
random value, raise that password's number in `secret_versions` in
`infra/terraform/dsv/envs/stg01/10-infra.tfvars`, then run
`make dsv-infra env=stg01`:

```hcl
secret_versions = { "dsv-db-password" = 2 }
```

The next deploy sets the new password in Postgres and Grafana:
`make deploy-dsv-app env=stg01`. Anyone signed in to Grafana with the old
password stays signed in for 1 day at most.

## Start the app over

When a deploy leaves the VM broken, purge the app and deploy it again:

```bash
make destroy-dsv-app env=stg01
make deploy-dsv-app env=stg01
```

- `make destroy-dsv-app` asks you to type the env name, then deletes:
  - every Docker container, volume, image and network on the VMs
  - the repo checkout, with its `.env`
- Docker, the systemd units and SSH access stay, as `make dsv-vms` left them.
- Data:
  - Postgres reloads from the raw zone on the next deploy.
  - Analytics data (dashboards, history) is lost for good.

## Tear it down

Destroy the VMs first, then the rest:

```bash
make destroy-dsv-vms env=stg01
make destroy-dsv-infra env=stg01
```

`make destroy-dsv-infra` refuses to run while the environment still has VMs.
`make destroy-dsv-vms` also removes the environment's SSH entry and known
host keys from this machine.

## Troubleshooting

This table lists the problems you're most likely to hit and how to fix them.

| Symptom | Fix |
| --- | --- |
| 403 when Terraform writes a Key Vault secret on the first apply | A new role assignment wasn't ready yet. Run the same target again. |
| `VaultAlreadyExists`, or the vault name is in use | A soft-deleted vault holds the name. Run `az keyvault list-deleted`, then `az keyvault purge -n kv-dsv-stg01-cac-001`. |
| `StorageAccountAlreadyTaken` | Storage account names are global. Change the name. |
| Terraform can't read its state: 403 `AuthorizationFailure` | The state firewall doesn't allow your IP address. Update `TF_VAR_home_ip` and run the same target again. |
| `make dsv-infra env=prod01` fails with 403 on `github_vm_power` or `github_snapshots` | The Terraform service principal's role condition is older than the role prod01 uses. Delete its Role Based Access Control Administrator assignment, then rerun `dsv-tf-sp-roles.sh` (step 1). |
| SSH or Key Vault times out after your IP address changed | Update `TF_VAR_home_ip` and run `make dsv-infra env=stg01`. |
| 409 `The maintenance configuration is being deleted` right after `make destroy-dsv-infra` | Azure is still cleaning up the old one, even though the delete said it succeeded. Wait 5 minutes, then run `make dsv-infra env=stg01` again. |

## Next steps

To learn how the Terraform state backend works, see
[Configure the Terraform azurerm backend](../terraform-state/configure-backend.md).
