# Build an environment

Build a DineSafeViz environment from nothing with three `make` targets. Every environment runs the same steps; only its settings differ.

```mermaid
flowchart LR
    prep["Set up once<br/>logins and settings files"] --> infra["make dsv-infra<br/>Azure resources,<br/>Cloudflare tunnel"]
    infra --> vms["make dsv-vms<br/>VM, then Ansible setup"]
    vms --> app["make deploy-dsv-app<br/>app and first data load"]
    app --> check["scripts/piv.sh<br/>result: PASS"]
```

- The examples use `stg01`. For another environment, change `stg01` in every command.
- Run every command from the repo root. From any other folder, `make` fails with `No rule to make target`.
- `stg02` is the throwaway test environment. To build, test and destroy it in one go, see [Run the IaC end-to-end test](../test/iac-e2e.md).

## Before you begin

Do these steps once per environment. The files you create here hold secrets or IDs, and none of them go into git.

You need:

- **Tools:** Terraform 1.17 or later, Azure CLI, `gh` (signed in with admin rights on the repo), `jq`, Python 3.14
- **A subscription** where an admin has:
  - registered the resource providers the stacks use (Terraform doesn't register them)
  - quota for the `Standard_B2ats_v2` VM size in `canadacentral`
- **An operator group** in Entra ID, named `sg-dsv-<env>-operators`
- **A service principal** for Terraform, with the Microsoft Graph permission `Application.ReadWrite.OwnedBy`

### 1. Create the Terraform state storage

Follow [Create the Terraform state storage](../terraform-state/create-state-storage.md). It also writes the values for the backend file:

```bash
cp infra/terraform/dsv/envs/backend.hcl.example infra/terraform/dsv/envs/stg01/backend.hcl
```

Fill in the resource group, storage account and container.

### 2. Give the service principal its roles

Sign in as `dsv-admin01` (`az login`), then run:

```bash
infra/scripts/bootstrap/dsv-tf-sp-roles.sh <subscription-id> <sp-app-id>
```

It assigns two roles on the subscription:

| Role | What it allows |
| --- | --- |
| `dsv Terraform Contributor` | Contributor, minus reading or regenerating storage account keys. This keeps the keys out of Terraform state. |
| Role Based Access Control Administrator | Assigning only the roles `10-infra` needs, and only to groups and service principals. |

The script doesn't update the condition on an RBAC Administrator assignment that already exists. To change it, delete that assignment, then rerun the script.

### 3. Create a Cloudflare API token

1. In the Cloudflare dashboard, open [API Tokens](https://dash.cloudflare.com/profile/api-tokens) and select **Create Token**.
2. Under **Custom token**, select **Get started**, and name it `dsv-stg01-terraform`.
3. Add these permissions:

   | Type | Item | Permission |
   | --- | --- | --- |
   | **Account** | **Cloudflare Tunnel** | **Edit** |
   | **Zone** | **DNS** | **Edit** |
   | **Zone** | **Zone** | **Read** |
   | **Zone** (`prod01` only) | **Single Redirect** | **Edit** |

4. Under **Account Resources**, include your account. Under **Zone Resources**, include the specific zone `dinesafeviz.com`.
5. Optional: under **Client IP Address Filtering**, limit the token to your public IP address. Update it when your address changes.
6. Select **Continue to summary**, then **Create Token**. Copy the token now, because Cloudflare shows it only once.

The dashboard says **Edit** where the Terraform provider docs say **Write**. They're the same permission.

### 4. Create the environment's SSH key

```bash
ssh-keygen -t ed25519 -f ~/.ssh/dsv-stg01_ed25519 -C dsv-stg01
```

### 5. Fill in the settings file

```bash
install -D -m 600 infra/scripts/dsv.env-example ~/.config/dsv/stg01.env
```

Every value is required. Keep the quotes around each one.

| Setting | Where to find it |
| --- | --- |
| `ARM_TENANT_ID`, `ARM_SUBSCRIPTION_ID`, `ARM_CLIENT_ID`, `ARM_CLIENT_SECRET` | The Terraform service principal's login |
| `CLOUDFLARE_API_TOKEN` | Step 3 |
| `TF_VAR_cloudflare_account_id` | [Find your Cloudflare account ID](https://developers.cloudflare.com/fundamentals/account/find-account-and-zone-ids/) |
| `DHI_USERNAME`, `DHI_TOKEN` | Your Docker username and a read-only [access token](https://app.docker.com/settings/personal-access-tokens), for pulling images from `dhi.io` |
| `TF_VAR_home_ip` | `curl -s https://api.ipify.org`, with no `/32` |
| `TF_VAR_operator_group_object_id` | `az ad group show -g sg-dsv-stg01-operators --query id -o tsv` |
| `DSV_SSH_KEY` | The private key from step 4 |

<!-- prettier-ignore -->
> [!IMPORTANT]
> Only the address in `TF_VAR_home_ip` can reach SSH, Key Vault, Storage and the Terraform state.

### 6. Let SSH read the generated host entries

`make dsv-vms` writes one file per environment to `~/.ssh/config.d/`. To use them, add this as the **first line** of `~/.ssh/config`:

```text
Include ~/.ssh/config.d/*
```

Then create the folder:

```bash
mkdir -p ~/.ssh/config.d
```

For why it works this way, see [About SSH access to the VMs](../../explanations/ssh-access.md).

### 7. Install Ansible and check your settings

```bash
make dsv-tools
infra/scripts/dsv-env.sh stg01 true && echo settings-ok
```

## Build the environment

Each Terraform step shows its plan and waits for you to type `yes`. A step with nothing to change asks nothing.

1. Build the Azure resources and the Cloudflare tunnel:

   ```bash
   make dsv-infra env=stg01
   ```

   This also stores the tunnel token and the `dhi.io` login in Key Vault, and gives the `stg01` GitHub environment its Azure login.

2. Build the VM and set it up:

   ```bash
   make dsv-vms env=stg01
   ```

   When it finishes, `ssh vm-dsv-stg01-cac-001` works with no host key prompt.

3. Deploy the app:

   ```bash
   make deploy-dsv-app env=stg01
   ```

   On a new environment, the playbook also downloads the data and deploys a second time.

4. Check that everything works:

   ```bash
   scripts/piv.sh stg01
   ```

   It ends with `result: PASS`. If a check fails, see [Verify an environment](../test/verify-an-environment.md#fix-common-fails).

## Change an environment

Edit the setting, then run the target again.

| To change | Edit | Then run |
| --- | --- | --- |
| Azure resources | `infra/terraform/dsv/envs/stg01/10-infra.tfvars` | `make dsv-infra env=stg01` |
| Hostname | `infra/terraform/dsv/envs/stg01/15-cloudflare.tfvars` | `make dsv-infra env=stg01` |
| VM size or disk | `infra/terraform/dsv/envs/stg01/20-vms.tfvars` | `make dsv-vms env=stg01` |
| Resource names | `infra/terraform/dsv/envs/stg01/naming.conf` | See [Naming convention](../../ref/naming/naming-convention.md#where-each-env-sets-it) first |
| Version to deploy | `infra/ansible/dsv/inventories/stg01/group_vars/all.yml` | `make deploy-dsv-app env=stg01` |
| VM setup or systemd units | `infra/ansible`, `deploy/systemd` | `make dsv-vms env=stg01` |

- To preview one stack: `make dsv-plan env=stg01 stack=10-infra`
- A deploy never installs VM settings or systemd units. Deploy the app first, then run `make dsv-vms`.
- A change to `dsv-imds-block.service` restarts Docker, so the site goes down briefly.

### Update your home IP address

When your address changes, SSH, Key Vault, Storage and the Terraform state stop letting you in.

1. Update `TF_VAR_home_ip` in `~/.config/dsv/stg01.env`.
2. Run `make dsv-infra env=stg01`. One run updates the SSH rule and all three firewalls.

### Rotate a password

1. Raise the password's number in `infra/terraform/dsv/envs/stg01/10-infra.tfvars`:

   ```hcl
   secret_versions = { "dsv-db-password" = 2 }
   ```

2. Write the new random value to Key Vault: `make dsv-infra env=stg01`
3. Set it in Postgres and Grafana: `make deploy-dsv-app env=stg01`

Anyone signed in to Grafana with the old password stays signed in for at most 1 day.

## Start the app over

When a deploy leaves the VM broken, purge the app and deploy it again:

```bash
make destroy-dsv-app env=stg01
make deploy-dsv-app env=stg01
```

<!-- prettier-ignore -->
> [!CAUTION]
> The purge deletes every Docker container, volume, image and network on the VM, plus the repo checkout. Grafana's own data is lost for good. Postgres reloads from Blob Storage on the next deploy.

It asks you to type the environment name first. Docker, the systemd units and SSH access stay.

## Tear it down

Destroy the VM first, then the rest:

```bash
make destroy-dsv-vms env=stg01
make destroy-dsv-infra env=stg01
```

- `make destroy-dsv-infra` refuses to run while the environment still has VMs.
- `make destroy-dsv-vms` also removes the environment's SSH entry and host keys from your workstation.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| 403 when Terraform writes a Key Vault secret on the first apply | A new role assignment wasn't ready yet. Run the same target again. |
| `VaultAlreadyExists`, or the vault name is in use | A soft-deleted vault holds the name. Run `az keyvault list-deleted`, then `az keyvault purge -n kv-dsv-stg01-cac-001`. |
| `StorageAccountAlreadyTaken` | Storage account names are global. Change the name. |
| 403 `AuthorizationFailure` when Terraform reads its state | [Update your home IP address](#update-your-home-ip-address). |
| SSH or Key Vault times out | [Update your home IP address](#update-your-home-ip-address). |
| 403 on `github_vm_power` or `github_snapshots` (`prod01`) | The service principal's role condition is out of date. Delete its RBAC Administrator assignment, then repeat [step 2](#2-give-the-service-principal-its-roles). |
| 409 `The maintenance configuration is being deleted` after a teardown | Azure is still cleaning up. Wait 5 minutes, then run `make dsv-infra env=stg01` again. |
