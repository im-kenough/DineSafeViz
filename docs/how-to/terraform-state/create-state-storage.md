# Create the Terraform state storage

Create the storage account that holds one environment's Terraform state. Do this once per environment, before its first build.

The account sits in its own resource group, which no Terraform stack manages. That way, a `terraform destroy` can't delete its own state.

## Before you begin

- Sign in with `az login` as `dsv-admin01`, or another user with Owner on the subscription. The Terraform service principal can't do this, because it can't give itself access.
- Have these values ready:
  - the subscription ID
  - your public IPv4 address: `curl -s https://api.ipify.org`
  - the app ID of the Terraform service principal

## Create it

1. Run the script:

   ```bash
   infra/scripts/bootstrap/dsv-tf-state.sh stg01 <subscription-id> <home-ip> <sp-app-id>
   ```

   It's safe to rerun. If the service principal doesn't exist yet, leave out the last value and rerun later with it.

2. Copy the three lines it prints into `infra/terraform/dsv/envs/stg01/backend.hcl`. Git ignores this file.

## What it makes

| Resource | Name for `stg01` | Settings |
| --- | --- | --- |
| Resource group | `rg-iac-stg01-cac-001` | `CanNotDelete` lock `lock-tfstate` |
| Storage account | `stiacstg01cac001` | No shared keys, no public blobs, TLS 1.2, versioning, 14-day soft delete, firewall open only to your home IP address |
| Container | `tfstate` | One blob per stack: `dsv/<env>/<stack>.tfstate` |
| Role assignments | n/a | Storage Blob Data Contributor for you and the service principal |

<!-- prettier-ignore -->
> [!IMPORTANT]
> State can hold secrets in plain text. Give the data role only to identities that need it.

## Verify

```bash
az storage blob list --account-name stiacstg01cac001 -c tfstate --auth-mode login -o table
```

An empty list means it works.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `waiting for the data role to apply` | Normal. A new role can take up to 5 minutes, and the script waits. |
| 403 after your home IP address changed | Update `TF_VAR_home_ip` in `~/.config/dsv/stg01.env`. The `make` targets then fix the firewall rule. |

## Next step

[Build the environment](../iac/build-an-environment.md).
