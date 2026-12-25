# Documentation

Pages are grouped by what you need, following [Diátaxis](https://diataxis.fr/).

```mermaid
flowchart LR
    q{"What do<br/>you need?"}
    q -- "Do something" --> howto["<b>How-to guides</b><br/>steps"]
    q -- "Look something up" --> ref["<b>Reference</b><br/>facts"]
    q -- "Understand why" --> exp["<b>Explanations</b><br/>background"]
```

New here? Start with [App architecture](ref/2-app-architecture.md), then [About the delivery pipeline](explanations/delivery-pipeline.md).

These pages describe `main`, which runs on `stg01`. Prod runs the last release, so it can be behind.

## How-to guides

| To | Read |
| --- | --- |
| **Deploy** | |
| Release a version to prod, or roll back | [Deploy to prod](how-to/deploy/deploy-prod.md) |
| Check or fix a stg deploy | [Check or fix a stg deploy](how-to/deploy/continuous-delivery-stg.md) |
| Turn a VM on or off | [Start or deallocate a VM](how-to/deploy/vm-power.md) |
| **Build infrastructure** | |
| Create, change or remove an environment | [Build an environment](how-to/iac/build-an-environment.md) |
| Store Terraform state for a new environment | [Create the state storage](how-to/terraform-state/create-state-storage.md) |
| Move prod to the new infrastructure | [Cut over prod01](how-to/iac/cut-over-prod01.md) |
| **Test** | |
| Run the checks and browser tests | [Test locally before you push](how-to/test/local-testing.md) |
| Check an environment after a deploy | [Verify an environment](how-to/test/verify-an-environment.md) |
| Test an infrastructure change on Azure | [Run the infrastructure test on stg02](how-to/test/iac-e2e.md) |
| **Maintain** | |
| Load new data, or fix a failed run | [Refresh the data](how-to/data/refresh-the-data.md) |
| Change a pinned version | [Update dependencies](how-to/dependencies/update-dependencies.md) |
| Have AI build an issue | [Use the software factory](how-to/software-factory/use-the-software-factory.md) |
| Record the README GIFs again | [Record the README GIFs](how-to/readme/record-readme-gifs.md) |

## Reference

| Topic | Pages |
| --- | --- |
| App | [Use cases](ref/1-use-cases.md), [App architecture](ref/2-app-architecture.md), [Restaurant search](ref/3-11-search.md), [Inspection pages](ref/3-8-data-inspect-reports.md), [Inspections dashboard](ref/3-9-data-inspect-analytics.md), [Colors](ref/appendix.md) |
| Data | [Data architecture](ref/3-1-data-architecture.md), [Data sources](ref/3-2-data-sources.md), [Database schema](ref/3-3-database.md), [Data mapping](ref/3-4-data-mapping.md), [Data readers](ref/3-10-data-readers.md) |
| Pipelines | [Ingest](ref/3-5-datapipe-ingest.md), [Seed](ref/3-6-datapipe-seed.md), [Refresh](ref/3-7-datapipe-refresh.md) |
| Delivery | [Continuous integration](ref/4-ci.md), [Security controls](ref/5-devsecops.md), [Testing](ref/9-testing.md), [Dependencies](ref/20-dependencies.md), [Software factory](ref/8-software-factory.md) |
| Infrastructure | [Azure resources](ref/6-azure-resources.md), [Scheduled jobs](ref/7-schedules.md), [Naming convention](ref/naming/naming-convention.md), [Azure regions](ref/naming/azure-regions.md) |

## Explanations

| Topic | Page |
| --- | --- |
| How a change reaches prod | [About the delivery pipeline](explanations/delivery-pipeline.md) |
| Why the data is stored and loaded this way | [About the data design](explanations/data-design.md) |
| How SSH to the VMs is set up | [About SSH access to the VMs](explanations/ssh-access.md) |
| What keeps AI use safe | [About AI use and its guardrails](explanations/ai-usage-and-guardrails.md) |

Design decisions, by release. They record what was decided at the time, and aren't updated:
[v0.4.0](explanations/design-decisions/v0.4.0/dd-0.4.0.md), [v0.5.0](explanations/design-decisions/v0.5.0/dd-v0.5.0-1.md), [v0.6.0](explanations/design-decisions/v0.6.0/dd-v0.6.0.md), [v0.7.0](explanations/design-decisions/v0.7.0/dd-v0.7.0.md), [v0.8.0](explanations/design-decisions/v0.8.0/dd-v0.8.0.md)

Old guides are in [`archived/`](archived/). Don't follow them: they no longer match the code.
