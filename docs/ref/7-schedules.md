# Scheduled jobs

Everything that runs on a timer. Check this page before you add a job, so that jobs don't overlap.

## On the VMs

| Job | When (Toronto time) | Where it's set |
| --- | --- | --- |
| Data pipeline: `pipeline.sh <env> run` | Monday to Friday, 07:30, plus up to 10 minutes | `deploy/systemd/dsv-pipeline.timer` |
| Grafana role reset | Every 5 minutes | `deploy/systemd/dsv-grafana-role-reset.timer` |
| OS patching, `stg01` and `stg02` | Saturday, 00:00 to 03:55. Can reboot | `maintenance_recur` in `infra/terraform/dsv/10-infra/variables.tf` |
| OS patching, `prod01` | Sunday, 00:00 to 03:55. Can reboot | `infra/terraform/dsv/envs/prod01/10-infra.tfvars` |

- If the VM was off at 07:30, the pipeline runs as soon as the VM starts.
- The role reset changes something only if the role's settings changed, or if a dashboard query didn't stop in time. See [Database schema](3-3-database.md#roles-and-grants).

## On GitHub

GitHub schedules are always in UTC, so the Toronto time moves by an hour with daylight saving. GitHub can start them late when it's busy.

| Job | When (UTC) | Toronto, winter | Toronto, summer | Where it's set |
| --- | --- | --- | --- | --- |
| Deallocate `stg01` | Monday to Friday, 04:00 | Sunday to Thursday, 23:00 | Monday to Friday, 00:00 | `.github/workflows/vm-power.yml` |
| Deallocate `stg01` after patching | Saturday, 09:30 | Saturday, 04:30 | Saturday, 05:30 | `.github/workflows/vm-power.yml` |
| Image rescan | Monday, 06:17 | Monday, 01:17 | Monday, 02:17 | `.github/workflows/rescan-images.yml` |
| Code scanning | Monday, 06:29 | Monday, 01:29 | Monday, 02:29 | `.github/workflows/code-scanning.yml` |
| DAST (ZAP baseline) | Monday, 06:41 | Monday, 01:41 | Monday, 02:41 | `.github/workflows/dast.yml` |
| Dependabot | Weekly, at a time GitHub picks | | | `.github/dependabot.yml` |

There's no stop on Friday night, because `stg01` must be on for patching.

## The week on stg01

Winter times. In summer, each stop is an hour later.

```mermaid
gantt
    dateFormat YYYY-MM-DD HH:mm
    axisFormat %a %H:%M
    tickInterval 12hour
    section Thursday
    Data pipeline  :2026-01-08 07:30, 40m
    Stop           :crit, 2026-01-08 23:00, 40m
    section Friday
    Data pipeline  :2026-01-09 07:30, 40m
    section Saturday
    OS patching    :active, 2026-01-10 00:00, 235m
    Stop           :crit, 2026-01-10 04:30, 40m
```

## Free times for a new VM job

| When | Use it? |
| --- | --- |
| Monday to Friday, 08:00 to 22:59 | Yes |
| Monday to Friday, 00:00 to 07:00 | On `prod01` only. `stg01` is off |
| Friday 23:00 to Saturday 05:30 | No. Stg is patching |
| Sunday 00:00 to 04:00 | No. Prod is patching |
