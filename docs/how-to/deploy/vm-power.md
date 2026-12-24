# Start or deallocate a VM

Workflow: `.github/workflows/vm-power.yml` (manual, plus a nightly schedule).

## Run it

- GitHub repo > **Actions** tab > **VM power** > **Run workflow**
- Pick:
  - **environment**: `stg01`, `stg02` or `prod01`
  - **action**: `start` or `deallocate`
- Click **Run workflow**
- A schedule also deallocates `stg01` (never `stg02` or `prod01`; `make dsv-iac-e2e` destroys stg02 itself) Sun–Thu 23:00 EST and Sat 04:30 EST; see `docs/ref/7-schedules.md`

## prod01 needs approval

- The job runs in the chosen GitHub environment
- `prod01` has a required reviewer, so the run waits until they approve it
  - `make dsv-infra env=prod01` stops if that reviewer is missing
  - Approve: open the run > **Review deployments** > tick `prod01` > **Approve and deploy**

## Why deallocate, not stop

- `deallocate` releases the VM's compute, so compute billing ends
  - Disks and the public IP are still billed
- `az vm stop` only powers off the OS; Azure keeps billing compute
  - The workflow never runs it

## Check the result

- Open the run > the job's last step prints the power state
  - `VM running` after start, `VM deallocated` after deallocate
- Or from a shell with `az` logged in:
  - `az vm get-instance-view -n vm-dsv-<env>-cac-001 -g rg-dsv-<env>-cac-001 --query "instanceView.statuses[1].displayStatus" -o tsv`
- After start, the site can take a few minutes to answer while containers come up

## Prerequisites

- The environment's secrets `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID` and the OIDC identity's role on the VM. `make dsv-infra` sets all of these (`infra/scripts/dsv-gh-vm-power-vars.sh`), so `gh` must be logged in with admin rights on the repo
- On prod01 that role can only start and stop the VM. On stg it can also run commands, because CI deploys with Run Command
- Limit each environment to the `main` branch: repo **Settings** > **Environments** > the env > **Deployment branches**. `make dsv-infra` does this for a new environment, and warns if an existing one is open to every branch
