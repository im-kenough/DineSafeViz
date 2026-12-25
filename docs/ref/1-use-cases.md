# Use cases

What visitors and the sysadmin can do, and where each one is tested or explained.

```mermaid
flowchart LR
    visitor([Visitor]) --> browse["Browse inspections"] & dash["View the dashboard"] & search["Search for a restaurant"]
    search --> history["View its history"]
    browse --> history
    admin([Sysadmin]) --> env["Run environments"] & deploy["Deploy and roll back"] & data["Refresh the data"] & secrets["Rotate secrets"]
```

## Visitors

| ID | A visitor can | Test |
| --- | --- | --- |
| UC-USR-01 | Browse inspections by quarter, month and day | `tests/e2e/test_inspections.py` |
| UC-USR-02 | View statistics on the inspections dashboard | `tests/e2e/test_dashboard.py` |
| UC-USR-03 | Search for a restaurant by name or address, in a list and on a map | `tests/e2e/test_search.py` |
| UC-USR-04 | See every inspection of one restaurant, newest first | `tests/e2e/test_establishment.py` |

A restaurant that was open before and after 2023 has two histories, because the city changed its IDs. See [Restaurant search](3-11-search.md#two-ids-for-one-restaurant).

## Sysadmin

| ID | The sysadmin can | How |
| --- | --- | --- |
| UC-SYS-01 | Build or destroy an environment | [Build an environment](../how-to/iac/build-an-environment.md) |
| | Start or stop a VM. `stg01` stops by itself most nights | [Start or deallocate a VM](../how-to/deploy/vm-power.md) |
| UC-SYS-02 | Deploy to stg, by merging to `main` | [Check or fix a stg deploy](../how-to/deploy/continuous-delivery-stg.md) |
| | Deploy to prod, by promoting a version | [Deploy to prod](../how-to/deploy/deploy-prod.md) |
| UC-SYS-03 | Refresh the data. A timer does it on weekday mornings | [Refresh the data](../how-to/data/refresh-the-data.md) |
| UC-SYS-04 | Restore prod from a snapshot of its OS disk. Every prod deploy takes one, and the newest three are kept | No guide yet, and never tested |
| UC-SYS-05 | Roll back prod to an earlier version, or revert a commit on stg | [Roll back prod](../how-to/deploy/deploy-prod.md#roll-back), [fix stg](../how-to/deploy/continuous-delivery-stg.md#fix-a-failed-deploy) |
| UC-SYS-06 | Rotate a secret | [Rotate a password](../how-to/iac/build-an-environment.md#rotate-a-password) |

- A deploy restarts the stack, so the site is down for a short time.
- Stg has no backups. Its data reloads from the raw zone.

## Not supported

These need more than one VM, and are planned for a later move to Kubernetes (AKS):

- deploys and secret rotation with no downtime
- failover to another region
- scheduled database backups
