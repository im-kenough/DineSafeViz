# Scheduled jobs

Every job that runs on a timer, in one place. Check here before adding a new
one, so jobs don't overlap.

## Times

All times are Toronto time (EST, UTC-5 in winter; EDT, UTC-4 in summer).

| Job | Where it's set | When | Runs on |
|---|---|---|---|
| Data pipeline refresh (`pipeline.sh <env> run`) | `deploy/systemd/dsv-pipeline.timer` | Mon–Fri 07:30, plus up to 10 min random delay | stg and prod VMs |
| Grafana role reset (`reset-grafana-role.sh`) | `deploy/systemd/dsv-grafana-role-reset.timer` | Every 5 minutes. Does something only if the role's settings changed or a dashboard query didn't stop in time | stg and prod VMs |
| OS patching (maintenance configuration) | `infra/terraform/dsv/10-infra/main.tf` (`maintenance_recur` in `variables.tf`) | Saturday 00:00–03:55 (`Eastern Standard Time`), can reboot | stg and prod VMs |
| Image rescan | `.github/workflows/rescan-images.yml` | Monday 06:17 UTC (01:17 EST / 02:17 EDT) | GitHub Actions |
| Code scanning | `.github/workflows/code-scanning.yml` | Monday 06:29 UTC (01:29 EST / 02:29 EDT), after the rescan | GitHub Actions |
| DAST (ZAP baseline) | `.github/workflows/dast.yml` | Monday 06:41 UTC (01:41 EST / 02:41 EDT), after code scanning | GitHub Actions |
| Dependabot | `.github/dependabot.yml` | Weekly, GitHub's default day and time | GitHub |
| VM auto-deallocate | `.github/workflows/vm-power.yml` | Sun–Thu 23:00 EST (`0 4 * * 1-5` UTC); Sat 04:30 EST (`30 9 * * 6` UTC); no Friday stop | stg01 VM |

## Notes

- **Data pipeline:**
  - `Persistent=true`: if the VM was off at 07:30, the run starts as soon as the VM boots.
- **Patching:**
  - It runs from Friday night into Saturday morning.
  - `Eastern Standard Time` is Windows' name for Toronto time. It follows daylight saving.
- **GitHub cron:**
  - It's always UTC, so the Toronto time moves by 1 hour with daylight saving.
  - GitHub can start scheduled jobs late when it's busy.
- **Jobs that touch the VMs:** the pipeline, the Grafana role reset, patching, and VM auto-deallocate.
- **VM auto-deallocate:**
  - GitHub runs it on its own servers, from the workflow on `main` only.
  - It calls Azure to deallocate the VMs, so the VMs don't need to be on.
  - No Friday stop: stg must be on for Saturday 00:00 patching.
  - Saturday's stop is at 04:30, after the patch window ends at 03:55.
  - In summer (EDT) each stop is 1 hour later: 00:00 and 05:30.
  - The 07:30 refresh catches up when the VM is next started (`Persistent=true`).

## Free slots for VM jobs

- **Weeknights:** 08:00–22:59 is clear, and so is 00:00–07:00. 23:00 Sun–Thu is taken by the auto-deallocate.
- **Friday 23:00 to Saturday 04:00:** avoid. The VM must be on for patching.
