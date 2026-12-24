# Cut over prod to the Terraform-built prod01

Moves `dinesafeviz.com` from the old hand-built prod (`vm01-dsv-prod01`, `rg-dsv-prod01`) to a new prod01 built with the same `make` targets as stg01.

- New names follow the [naming convention](../../ref/naming/naming-convention.md): `rg-dsv-prod01-cac-001`, `vm-dsv-prod01-cac-001`, `kv-dsv-prod01-cac-001`, `stdsvprod01cac001`
- Settings: `infra/terraform/dsv/envs/prod01/`, `infra/ansible/dsv/inventories/prod01/`
- `www.dinesafeviz.com` redirects (301) to `dinesafeviz.com`, set by `www_redirect` in `15-cloudflare.tfvars`
- Downtime: from step 5 until step 8 finishes (roughly 30 to 60 minutes)
- Run every command from the repo root

## Before the downtime

Do these steps while the old prod still serves the site.

1. Optional: rename the subscription to `sub-dsv-prod01-cac-001` (same ID), like stg01.
2. Create the prod01 state storage, signed in as `dsv-admin01`:
   - `infra/scripts/bootstrap/dsv-tf-state.sh prod01 <prod-subscription-id> <your-home-ip> <prod-tf-sp-app-id>`
   - Put the three lines it prints in `infra/terraform/dsv/envs/prod01/backend.hcl` (gitignored)
   - The old `rg-dsv-prod01-iac` holds no state; delete it after the cutover
3. Check `~/.config/dsv/prod01.env`, using the prod Terraform SP login. See [Build an environment](build-an-environment.md#before-you-begin):
   - `TF_VAR_operator_group_object_id`: `az ad group show -g sg-dsv-prod01-operators --query id -o tsv`
   - `CLOUDFLARE_API_TOKEN`, `TF_VAR_cloudflare_account_id`, `TF_VAR_home_ip`
   - `DHI_USERNAME`, `DHI_TOKEN`: the `dhi.io` login
   - The prod token needs one more row than stg's, for the `www` redirect: **Zone** > **Single Redirect** > **Edit** (API name: `Dynamic URL Redirects Write`)
   - `DSV_SSH_KEY="$HOME/.ssh/dsv-prod01_ed25519"`, made with `ssh-keygen -t ed25519 -f ~/.ssh/dsv-prod01_ed25519 -C dsv-prod01`
4. Check the settings: `infra/scripts/dsv-env.sh prod01 true && echo settings-ok`

## The cutover

5. In the Cloudflare dashboard, delete the DNS records for `dinesafeviz.com` and `www.dinesafeviz.com`. The site is down from here.
   - Terraform can't create these records while the old ones exist.
6. Build the Azure resources, the tunnel and the `www` redirect: `make dsv-infra env=prod01`
7. Copy the CSV history from the old prod, signed in as `dsv-admin01`:
   - `infra/scripts/bootstrap/dsv-copy-raw-zone.sh prod01 <prod-subscription-id> stdsvprod01`
   - It ends with `copied <n> blobs from stdsvprod01 to stdsvprod01cac001`
   - Run it before the first deploy. Otherwise the deploy starts from today's Toronto Open Data file only, and the script then refuses the non-empty raw zone
8. Build the VM, then deploy the release in `dsv_ref` (`group_vars/all.yml`):
   - `make dsv-vms env=prod01`
   - `make deploy-dsv-app env=prod01`
9. Check the site is back:
   - `https://dinesafeviz.com/` and `https://dinesafeviz.com/analytics/` load
   - `curl -sI https://www.dinesafeviz.com/` shows `301` and `location: https://dinesafeviz.com/`

## After the cutover

- Stop the old VM: `az vm deallocate -g rg-dsv-prod01 -n vm01-dsv-prod01 --subscription <prod-subscription-id>`
- After a few good days, delete the old prod:
  - `rg-dsv-prod01` (remove `lock-rg-dsv-prod01` first), `rg-dsv-prod01-snapshots`, `rg-dsv-prod01-iac`
  - the Cloudflare tunnel `tun-dsv-prod01`
- Then update the docs that still describe the old prod (`docs/how-to/initial-setup/*prod*`, `docs/how-to/deploy/deploy-prod.md`, `docs/ref/6-azure-resources.md`, `deploy/prod.env-example`)

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| Step 6 fails: a record with that host already exists | Step 5 missed a record. Delete it, then rerun `make dsv-infra env=prod01`. |
| Step 6 fails creating `cloudflare_ruleset.www_redirect`: a ruleset for that phase exists | The zone already has Single Redirects from the dashboard. Delete them (**Rules** > **Redirect Rules**), then rerun. |
| Step 6 fails with 403 on the ruleset | The Cloudflare token lacks **Single Redirect** > **Edit** (step 3). |
| Step 7 keeps waiting for access, then stops | The old account's firewall doesn't allow your IP. Add it, then rerun. |
| Step 7 stopped halfway, and now refuses because the new raw zone has blobs | Give yourself Storage Blob Data Contributor on `stdsvprod01cac001`, run `az storage blob delete-batch --auth-mode login --account-name stdsvprod01cac001 -s dinesafe`, then rerun step 7. Only do this before the first deploy. |

## Known gaps

- `rg_lock` is `false`. The Terraform SP's role blocks `Microsoft.Authorization` writes, so it can't create the lock.
