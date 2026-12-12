# Cut over prod to the Terraform-built prod01

Moves `dinesafeviz.com` from the old hand-built prod (`vm01-dsv-prod01`, `rg-dsv-prod01`) to a new prod01 built with the same `make` targets as stg01.

- New names follow the [naming convention](../../ref/naming/naming-convention.md): `rg-dsv-prod01-cac-001`, `vm-dsv-prod01-cac-001`, `kv-dsv-prod01-cac-001`, `stdsvprod01cac001`
- Settings: `infra/terraform/dsv/envs/prod01/`, `infra/ansible/dsv/inventories/prod01/`
- Downtime: from step 6 until step 9 finishes (roughly 30 to 60 minutes)
- Run every command from the repo root

## Before the downtime

Do these steps while the old prod still serves the site.

1. Optional: rename the subscription to `sub-dsv-prod01-cac-001` (same ID), like stg01.
2. Create the prod01 state storage, signed in as `dsv-admin01`:
   - `infra/scripts/bootstrap/dsv-tf-state.sh prod01 <prod-subscription-id> <prod-tf-sp-app-id>`
   - Put the three lines it prints in `infra/terraform/dsv/envs/prod01/backend.hcl` (gitignored)
   - The old `rg-dsv-prod01-iac` holds no state; delete it after the cutover
3. Check `~/.config/dsv/prod01.env`, using the prod Terraform SP login. See [Build an environment](build-an-environment.md#before-you-begin):
   - `TF_VAR_operator_group_object_id`: `az ad group show -g sg-dsv-prod01-operators --query id -o tsv`
   - `CLOUDFLARE_API_TOKEN`, `TF_VAR_cloudflare_account_id`, `TF_VAR_home_ip`
   - `DSV_SSH_KEY="$HOME/.ssh/dsv-prod01_ed25519"`, made with `ssh-keygen -t ed25519 -f ~/.ssh/dsv-prod01_ed25519 -C dsv-prod01`
4. Check the settings: `infra/scripts/dsv-env.sh prod01 true && echo settings-ok`
5. Back up the old raw zone (the CSV history) to this machine:

   ```bash
   mkdir -p ~/dsv-backup/stdsvprod01-$(date +%F)
   az storage blob download-batch --auth-mode login --account-name stdsvprod01 \
     -s dinesafe -d ~/dsv-backup/stdsvprod01-$(date +%F)
   ```

## The cutover

6. In the Cloudflare dashboard, delete the DNS records for `dinesafeviz.com` and `www.dinesafeviz.com`. The site is down from here.
   - Terraform can't create the `dinesafeviz.com` record while the old one exists.
7. Build the Azure resources and the tunnel: `make dsv-infra env=prod01`
8. Restore the CSV history before the first deploy, so the app loads it instead of starting from today's data:

   ```bash
   az storage blob upload-batch --auth-mode login --account-name stdsvprod01cac001 \
     -d dinesafe -s ~/dsv-backup/stdsvprod01-<date>
   ```

9. Build the VM, then deploy the release in `dsv_ref` (`group_vars/all.yml`):
   - `make dsv-vms env=prod01`
   - `make deploy-dsv-app env=prod01`
10. Check that `https://dinesafeviz.com/` loads. The site is back.

## After the cutover

- Stop the old VM: `az vm deallocate -g rg-dsv-prod01 -n vm01-dsv-prod01 --subscription <prod-subscription-id>`
- After a few good days, delete the old prod:
  - `rg-dsv-prod01` (remove `lock-rg-dsv-prod01` first), `rg-dsv-prod01-snapshots`, `rg-dsv-prod01-iac`
  - the Cloudflare tunnel `tun-dsv-prod01`
- Then update the docs that still describe the old prod (`docs/how-to/initial-setup/*prod*`, `docs/how-to/deploy/deploy-prod.md`, `docs/ref/6-azure-resources.md`, `deploy/prod.env-example`)

## Known gaps

- `www.dinesafeviz.com` isn't served after step 6. The tunnel module routes one hostname. A free Cloudflare redirect rule (`www` to the apex), with a proxied `www` DNS record, can fix it.
- `rg_lock` is `false`. The Terraform SP's role blocks `Microsoft.Authorization` writes, so it can't create the lock.
