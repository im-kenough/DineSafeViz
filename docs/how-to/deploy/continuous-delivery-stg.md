# How continuous delivery to stg works

Job: `deploy-stg` in `.github/workflows/ci.yml` (runs after `publish-images`).

## Trigger

- Every push to `main` that publishes images runs `deploy-stg` after `publish-images`

## Target

- Repo variable `CD_TARGET_ENV` picks the stg VM (`stg02` now)
- Switch to `stg01`:
  - Settings > Secrets and variables > Actions > Variables > set `CD_TARGET_ENV=stg01`

## How it deploys

- OIDC login to Azure
- Checks the VM power state
- Verifies that `ci.yml` built and signed both images from this commit (`scripts/verify-images.sh`), and stops if it didn't
- Azure Run Command runs `scripts/deploy.sh <env> main` as `dsv-vm-admin` on the VM
  - No SSH, no open ports

## VM off, deploy skipped

- The nightly auto-deallocate turns stg off; see [schedules](../../ref/7-schedules.md)
- To catch up, either:
  - Start the VM ([VM power](vm-power.md)) and run `scripts/deploy.sh <env> main` on it
  - Or re-run the CI run

## Check stg after a deploy

- Wait until `deploy-stg` finishes, with the VM on
- If `deploy/systemd/` or `infra/ansible/` changed, run `make dsv-vms env=<env>`. A deploy doesn't install those
- From your workstation, run it for the env in `CD_TARGET_ENV`:

  ```bash
  scripts/piv.sh <env>
  ```

- What you need first, and how to read the result: [Verify an environment](../test/verify-an-environment.md)

## Reading a failure

- The job log shows the last 4 KB of deploy output
  - It names the failing services, but not their logs: the job log is public,
    and those logs hold visitors' addresses and searches
  - To read them, run `docker compose logs --tail 50 <service>` on the VM
- The line `DSV_DEPLOY_EXIT_<random>=` shows the exit code `deploy.sh` returned
- `App not installed on vm01-dsv-<env>`: the VM is new and has no repo yet
  - Run `make deploy-dsv-app env=<env>` once, then re-run the CI run

- `can't verify that ci.yml signed ...`: GitHub or Sigstore may be down. Re-run later
- `... in GHCR, but the verified image is ...`: `main` moved during the deploy. The newer commit's own run deploys it
- `can't read dsv-dhi-...` or `can't log in to dhi.io`: the login is missing from the env's Key Vault, or wrong
  - Fix `DHI_USERNAME` and `DHI_TOKEN` in `~/.config/dsv/<env>.env`
  - Run `infra/scripts/dsv-env.sh <env> infra/scripts/dsv-put-dhi-login.sh`, then re-run
- `failed to fetch anonymous token` for `dhi.io`: the first deploy that switches to these images still
  runs the old `deploy.sh`, which doesn't log in. Nothing changes on the site. Re-run it once.

## Limits

- One deploy at a time: a new one is queued, not cancelled
- Run Command runs for at most 90 minutes
