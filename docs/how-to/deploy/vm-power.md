# Start or deallocate a VM

Use the **VM power** workflow (`.github/workflows/vm-power.yml`) to turn an environment's VM on, or to turn it off and stop paying for compute.

## Run it

1. On GitHub, open **Actions** > **VM power** > **Run workflow**.
2. Pick the **environment** (`stg01`, `stg02` or `prod01`) and the **action** (`start` or `deallocate`).
3. Click **Run workflow**.
4. `prod01` only: open the run, then **Review deployments** > tick `prod01` > **Approve and deploy**.

Or from a terminal:

```bash
gh workflow run vm-power.yml -f environment=stg01 -f action=start
```

A schedule also deallocates `stg01` most nights. See [Scheduled jobs](../../ref/7-schedules.md).

## Check the result

The job's last step prints `VM running` or `VM deallocated`. After a start, give the site a few minutes to come up.

To check from a terminal signed in to Azure:

```bash
az vm get-instance-view -g rg-dsv-stg01-cac-001 -n vm-dsv-stg01-cac-001 \
  --query "instanceView.statuses[1].displayStatus" -o tsv
```

## Good to know

- **Deallocate, never stop.** `deallocate` ends compute billing. `az vm stop` only powers off the OS, and Azure keeps billing.
- Disks and the public IP address are billed either way.

## If the login fails

`make dsv-infra env=<env>` sets up everything the workflow needs: the GitHub environment, its Azure login, and the role on the VM. Run it again after a rebuild, because a rebuild makes a new login.

- `prod01` must have a required reviewer. `make dsv-infra env=prod01` stops if it's missing.
- Each environment should accept only the `main` branch: **Settings** > **Environments** > the environment > **Deployment branches**.
