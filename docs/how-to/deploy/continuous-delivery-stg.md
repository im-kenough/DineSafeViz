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
- Azure Run Command runs `scripts/deploy.sh <env> main` as `dsv-vm-admin` on the VM
  - No SSH, no open ports

## VM off, deploy skipped

- The nightly auto-deallocate turns stg off; see [schedules](../../ref/7-schedules.md)
- To catch up, either:
  - Start the VM ([VM power](vm-power.md)) and run `scripts/deploy.sh <env> main` on it
  - Or re-run the CI run

## Reading a failure

- The job log shows the last 4 KB of deploy output
  - It names the failing services, but not their logs: the job log is public,
    and those logs hold visitors' addresses and searches
  - To read them, run `docker compose logs --tail 50 <service>` on the VM
- The line `DSV_DEPLOY_EXIT_<random>=` shows the exit code `deploy.sh` returned
- `App not installed on vm01-dsv-<env>`: the VM is new and has no repo yet
  - Run `make deploy-dsv-app env=<env>` once, then re-run the CI run

- `can't log in to dhi.io`: check `dsv-dhi-username` and `dsv-dhi-token` in the env's Key Vault
- The first deploy that switches to the `dhi.io` images fails at the pull, because the old `deploy.sh`
  is still the one running. Nothing changes on the site. Re-run it once.

## Limits

- One deploy at a time: a new one is queued, not cancelled
- Run Command runs for at most 90 minutes
