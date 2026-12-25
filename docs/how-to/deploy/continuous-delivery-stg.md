# Check or fix a stg deploy

Every push to `main` deploys to stg by itself, through the `deploy-stg` job in `.github/workflows/ci.yml`. Use this page to check a deploy, catch up a missed one, or fix a failed one. For how it works, see [About the delivery pipeline](../../explanations/delivery-pipeline.md).

## Check a deploy

1. Wait for `deploy-stg` to finish. Its summary says one of:
   - `Deploy of ... exit 0`: it worked
   - `VM off, deploy skipped`: see [Catch up a skipped deploy](#catch-up-a-skipped-deploy)
   - `A newer commit on main exists`: that commit's own run deploys instead
2. If `deploy/systemd/` or `infra/ansible/` changed, run `make dsv-vms env=stg01`. A deploy doesn't install those.
3. From your workstation:

   ```bash
   scripts/piv.sh stg01
   ```

   It ends with `result: PASS`. To read the result, see [Verify an environment](../test/verify-an-environment.md).

## Catch up a skipped deploy

stg01 is [deallocated most nights](../../ref/7-schedules.md), so merges made while it's off aren't deployed.

1. [Start the VM](vm-power.md).
2. Rerun the `deploy-stg` job from the newest run on `main`.

## Fix a failed deploy

The job log shows the last 4 KB of output and names the failing services. It leaves out their logs, because the job log is public and those logs hold visitors' addresses and searches. To read them:

```bash
ssh vm-dsv-stg01-cac-001
cd ~/DineSafeViz
docker compose logs --tail 50 <service>
```

| Error | Fix |
| --- | --- |
| `App not installed on vm-dsv-...` | The VM is new. Run `make deploy-dsv-app env=stg01` once, then rerun the job. |
| `can't verify that ci.yml built and signed ...` | GitHub or Sigstore may be down. Rerun later. |
| `... in GHCR, but the verified image is ...` | The image tag changed during the deploy. Rerun the job. |
| `can't read dsv-dhi-...`, or `can't log in to dhi.io` | Fix `DHI_USERNAME` and `DHI_TOKEN` in `~/.config/dsv/stg01.env`, run `infra/scripts/dsv-env.sh stg01 infra/scripts/dsv-put-dhi-login.sh`, then rerun. |

## Deploy to another stg environment

The repository variable `CD_TARGET_ENV` picks the target. It's set to `stg01`.

1. Open **Settings** > **Secrets and variables** > **Actions** > **Variables**.
2. Set `CD_TARGET_ENV` to another stg environment, such as `stg02`. The job refuses anything that isn't stg.
