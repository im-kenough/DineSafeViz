# Cut over prod to the Terraform-built prod01

Move `dinesafeviz.com` from the old hand-built prod to a `prod01` built with the same `make` targets as `stg01`.

<!-- prettier-ignore -->
> [!NOTE]
> As of December 25, 2026, the new `prod01` is live and the old VM is deallocated. Only [Clean up the old prod](#clean-up-the-old-prod) is left.

```mermaid
flowchart LR
    prep["Prepare<br/>old site still up"] --> dns["Delete the<br/>DNS records"]
    dns --> infra["Build Azure<br/>and the tunnel"]
    infra --> data["Copy the<br/>CSV history"]
    data --> app["Build the VM,<br/>deploy, verify"]
    app --> clean["Clean up<br/>the old prod"]
    subgraph down["Site down: 30 to 60 minutes"]
        dns
        infra
        data
        app
    end
```

| | Old prod | New prod |
| --- | --- | --- |
| Resource group | `rg-dsv-prod01` | `rg-dsv-prod01-cac-001` |
| VM | `vm01-dsv-prod01` | `vm-dsv-prod01-cac-001` |
| Storage account | `stdsvprod01` | `stdsvprod01cac001` |
| Settings | Set by hand | `infra/terraform/dsv/envs/prod01/`, `infra/ansible/dsv/inventories/prod01/` |

Run every command from the repo root.

## Before the downtime

The old prod still serves the site during these steps.

1. Do every step in [Before you begin](build-an-environment.md#before-you-begin), with `prod01` in place of `stg01`. The Cloudflare token needs the extra **Single Redirect** permission.
2. Check the settings:

   ```bash
   infra/scripts/dsv-env.sh prod01 true && echo settings-ok
   ```

## Cut over

1. In the Cloudflare dashboard, delete the DNS records for `dinesafeviz.com` and `www.dinesafeviz.com`. **The site is down from here.** Terraform can't create these records while the old ones exist.
2. Build the Azure resources, the tunnel and the `www` redirect:

   ```bash
   make dsv-infra env=prod01
   ```

3. Copy the CSV history, signed in as `dsv-admin01`:

   ```bash
   infra/scripts/bootstrap/dsv-copy-raw-zone.sh prod01 <prod-subscription-id> stdsvprod01
   ```

   Do this before the first deploy. A deploy fills the new storage with today's file only, and the script refuses to copy into storage that isn't empty.

4. Build the VM, then deploy the release set in `dsv_ref`:

   ```bash
   make dsv-vms env=prod01
   make deploy-dsv-app env=prod01
   ```

5. Check the site:

   ```bash
   scripts/piv.sh prod01
   ```

   It ends with `result: PASS`. If a check fails, see [Verify an environment](../test/verify-an-environment.md#fix-common-fails).

## Clean up the old prod

1. Stop the old VM:

   ```bash
   az vm deallocate -g rg-dsv-prod01 -n vm01-dsv-prod01 --subscription <prod-subscription-id>
   ```

2. After a few good days, delete:
   - the resource groups `rg-dsv-prod01`, `rg-dsv-prod01-snapshots` and `rg-dsv-prod01-iac` (remove its `lock-tfstate` lock first)
   - the Cloudflare tunnel `tun-dsv-prod01`

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `make dsv-infra` fails: a record with that host already exists | A DNS record is left over from step 1. Delete it, then rerun. |
| `make dsv-infra` fails on `cloudflare_ruleset.www_redirect`: a ruleset for that phase exists | The zone has redirects made in the dashboard. Delete them under **Rules** > **Redirect Rules**, then rerun. |
| `make dsv-infra` fails with 403 on the ruleset | The Cloudflare token lacks **Single Redirect** > **Edit**. |
| The copy keeps waiting for access, then stops | The old account's firewall doesn't allow your IP address. Add it, then rerun. |
| The copy stopped halfway, and now refuses because the new storage has blobs | Before the first deploy only: give yourself Storage Blob Data Contributor on `stdsvprod01cac001`, empty it with the command below, then rerun the copy. |

```bash
az storage blob delete-batch --auth-mode login --account-name stdsvprod01cac001 -s dinesafe
```
