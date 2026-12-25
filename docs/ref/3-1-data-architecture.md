# Data architecture

How inspection data gets from Toronto Open Data to the site. For why it works this way, see [About the data design](../explanations/data-design.md).

```mermaid
flowchart LR
    toronto["Toronto<br/>Open Data"] -- ingest --> blob[("Raw zone<br/>Azure Blob<br/><i>bronze</i>")]
    blob -- "seed or refresh" --> db[("Postgres<br/><i>silver</i>")]
    db --> app["Web pages"]
    db --> grafana["Inspections<br/>dashboard"]
```

| Layer | Holds | Where |
| --- | --- | --- |
| Bronze, the raw zone | Files exactly as Toronto published them | Azure Blob container `dinesafe` |
| Silver | Clean rows, without duplicates | Postgres tables `inspections` and `establishment_search` |

## Pages in this section

| Topic | Page |
| --- | --- |
| The source files | [Data sources](3-2-data-sources.md) |
| Tables, indexes and roles | [Database schema](3-3-database.md) |
| How CSV columns become database columns | [Data mapping](3-4-data-mapping.md) |
| The three pipelines | [Ingest](3-5-datapipe-ingest.md), [seed](3-6-datapipe-seed.md), [refresh](3-7-datapipe-refresh.md) |
| What reads the data | [Data readers](3-10-data-readers.md), [inspection pages](3-8-data-inspect-reports.md), [dashboard](3-9-data-inspect-analytics.md), [search](3-11-search.md) |

## Pipelines

The code is in `src/dsv-pipeline/`.

| Pipeline | From → to | Runs when |
| --- | --- | --- |
| [Ingest](3-5-datapipe-ingest.md) | Toronto → raw zone | Toronto has a newer file |
| [Seed](3-6-datapipe-seed.md) | Raw zone → Postgres, every row | The table is empty, or the raw zone has a new historical folder |
| [Refresh](3-7-datapipe-refresh.md) | Raw zone → Postgres, recent rows | The newest recent file isn't loaded yet |

## Commands

Everything runs through `scripts/pipeline.sh <env> <command>`, which starts the `dsv-pipeline` container once.

| Command | Does | Started by |
| --- | --- | --- |
| `run` | Ingest, load, then fail if the newest data is over 10 days old | `dsv-pipeline.timer`, on [weekday mornings](7-schedules.md) |
| `load` | Seed, refresh or skip. Never contacts Toronto | `scripts/deploy.sh`, on every deploy |
| `ingest` | Ingest only | You |

| Flag | With | Does |
| --- | --- | --- |
| `--force` | `ingest`, `run` | Downloads the recent file even if it isn't newer |
| `--force` | `load` | Loads the newest file even if it's already loaded |
| `--historical` | `ingest`, `run` | Downloads the historical files again. The next load then seeds |

A step starts only if the one before it worked. To run these by hand, see [Refresh the data](../how-to/data/refresh-the-data.md).

### Load decision

`load` picks what to do from the state of the database:

```mermaid
flowchart LR
    start([load]) --> lock["Wait for any<br/>other load"]
    lock --> empty{"Table empty, or new<br/>historical folder?"}
    empty -- yes --> seed["Seed"]
    empty -- no --> cur{"Newest file<br/>already loaded?"}
    cur -- yes --> skip(["Skip"])
    cur -- "no, or --force" --> refresh["Refresh"]
    seed --> commit["Log it in load_log,<br/>commit"]
    refresh --> commit
```

It compares file paths with `load_log`, not file contents.

## What happens on each event

| Event | Raw zone | Postgres |
| --- | --- | --- |
| First deploy, raw zone filled | Read | Schema created, then seeded |
| First deploy, raw zone empty | n/a | Schema created, then the deploy fails |
| Later deploy | Read | Migrations run, then seed, refresh or skip |
| Timer | New folder, if Toronto has new data | Migrations run, then seed, refresh or skip |
| Container restart | Unchanged | Unchanged |
| Database volume deleted | Unchanged | The next deploy seeds it |

If a later deploy can't load, it prints a warning and the site keeps the data it has.

<!-- prettier-ignore -->
> [!IMPORTANT]
> On a new stg or prod environment, fill the raw zone before the first deploy: `scripts/pipeline.sh <env> ingest`. See [Build an environment](../how-to/iac/build-an-environment.md).

## Environments

| | dev | stg | prod |
| --- | --- | --- | --- |
| Raw zone | stg's, read-only | `stdsvstg01cac001` | `stdsvprod01cac001` |
| Commands | `load` | All | All |
| Timer | No | Yes | Yes |
| Signs in to storage as | Your `az login` | The VM's managed identity | The VM's managed identity |
| Pipeline image | Built from `src/` | `sha-<commit>` from GHCR | `X.Y.Z` from GHCR |

## Access

| From → to | Identity | Rights |
| --- | --- | --- |
| Pipeline → raw zone, on a VM | Managed identity `id-dsv-<env>-cac-001` | Storage Blob Data Contributor on the container |
| Pipeline → raw zone, on dev | You | Storage Blob Data Reader on stg's container |
| Pipeline → Postgres | `dinesafe_migrator` | Select, insert and delete |

- `pipeline.sh` gets a storage token for each run, passes it as a file only you can read, and deletes it afterwards.
- Storage allows only Entra ID sign-in, from the VM's subnet and the operator's home IP address. See [Azure resources](6-azure-resources.md).

## Failures

A failed run never breaks the site: it keeps the last good data.

| Failure | Result |
| --- | --- |
| Toronto is down, or a file fails its checks | Nothing is uploaded or loaded |
| Storage can't be reached | Nothing is loaded |
| A load fails partway | Rolled back |
| The newest data is over 10 days old | Loaded, but the run is marked failed |
| A run takes over 30 minutes | systemd stops it. Rolled back |

Nothing alerts you to a failed run. It shows only as a failed `dsv-pipeline.service`, in its log, and in [`piv.sh`](../how-to/test/verify-an-environment.md).
