# Database schema

The tables, indexes and roles in the `dinesafe` Postgres database. They're defined in `src/dsv-db/init.sql` and `src/dsv-db/migrations/`.

| Table | One row is | Rows | Written by |
| --- | --- | --- | --- |
| [`inspections`](#inspections) | One infraction, or one clean inspection | About 514,000 | Every load |
| [`establishment_search`](#establishment_search) | One name and address a restaurant has had | About 38,000 | Every load |
| [`load_log`](#load_log) | One successful load | One per load | Every load |

No foreign keys link them.

```mermaid
erDiagram
    inspections {
        SERIAL id PK
        TEXT establishment_id "indexed"
        TEXT inspection_id
        TEXT establishment_name "indexed"
        TEXT establishment_type
        TEXT establishment_address "indexed"
        TEXT infraction_details
        TEXT infraction_category
        DATE inspection_date "indexed"
        TEXT severity
        TEXT action
        TEXT outcome
        TEXT outcome_date
        TEXT amount_fined
        DOUBLE_PRECISION latitude
        DOUBLE_PRECISION longitude
        TEXT unique_id
        TEXT establishment_status
        TEXT min_inspections_per_year
        TEXT street "split at load"
        TEXT unit "split at load"
        TEXT postal_code "split at load"
    }
    load_log {
        SERIAL id PK
        TIMESTAMPTZ loaded_at "default now()"
        TEXT kind "seed or refresh"
        TEXT recent_path
        TEXT historical_path "seed only"
        INTEGER rows_deleted
        INTEGER rows_inserted
    }
    establishment_search {
        TEXT establishment_id
        TEXT establishment_name "indexed"
        TEXT establishment_address "indexed"
        TEXT street
        TEXT unit
        TEXT postal_code
        TEXT latest_name
        TEXT latest_street
        TEXT latest_unit
        TEXT latest_status
        DATE last_inspected
        DATE first_inspected
        INTEGER inspection_count
        TEXT establishment_type
        DOUBLE_PRECISION latitude
        DOUBLE_PRECISION longitude
    }
```

## Tables

### `inspections`

An inspection is one `(establishment_id, inspection_date)` pair, and has one row per infraction. The restaurant's details repeat on every row.

| Column | Type | `NULL` when | Read by |
| --- | --- | --- | --- |
| `id` | SERIAL PK | Never | — |
| `establishment_id` | TEXT | Never | App, stats, dashboard |
| `inspection_id` | TEXT | Recent rows | — |
| `establishment_name` | TEXT | Never | App |
| `establishment_type` | TEXT | Recent rows | App, dashboard |
| `establishment_address` | TEXT | Never | App (sort tiebreak) |
| `infraction_details` | TEXT | Clean inspection | App, dashboard |
| `infraction_category` | TEXT | Historical rows, clean inspection | App, dashboard |
| `inspection_date` | DATE | Never | App, stats, dashboard |
| `severity` | TEXT | Clean inspection | App, dashboard |
| `action` | TEXT | Recent rows, clean inspection | App |
| `outcome` | TEXT | No prosecution (about 99% of rows) | App |
| `outcome_date` | TEXT | Historical rows, no outcome | App |
| `amount_fined` | TEXT | No fine | App |
| `latitude`, `longitude` | DOUBLE PRECISION | Never | App |
| `unique_id` | TEXT | Historical rows | — |
| `establishment_status` | TEXT | Never | App, dashboard |
| `min_inspections_per_year` | TEXT | Recent rows | — |
| `street` | TEXT | Never | App |
| `unit` | TEXT | No unit found (about 78% of rows) | App |
| `postal_code` | TEXT | Historical rows, recent `None` | App |

- *Never* is what the data shows. Only `id` can't be null by rule.
- *App* is the web pages, *stats* is the home page totals, and *dashboard* is Grafana.
- `unique_id IS NULL` selects the historical rows.
- The table takes about 198 MB after a seed: 122 MB of rows and 76 MB of indexes (December 24, 2026).

### `establishment_search`

A small copy of the data that `/search` reads. See [Restaurant search](3-11-search.md).

- The first columns, up to `postal_code`, are what search matches.
- The rest are the restaurant's latest details and totals. They're the same on all of its rows.
- `latitude` and `longitude` are null if no row has usable ones.

`rebuild_establishment_search()` empties and refills it in about 3 seconds, as part of each load.

### `load_log`

The newest row says what's loaded. The [load decision](3-1-data-architecture.md#load-decision) reads it.

| Column | Type | Notes |
| --- | --- | --- |
| `id` | SERIAL PK | Newest row = highest `id` |
| `loaded_at` | TIMESTAMPTZ | `NOT NULL`, defaults to `now()` |
| `kind` | TEXT | `NOT NULL`, `CHECK (kind IN ('seed', 'refresh'))` |
| `recent_path` | TEXT | `NOT NULL`. For example, `recent/20261012T113012Z/Dinesafe.csv` |
| `historical_path` | TEXT | Seed only. For example, `historical/20261005T140211Z/` |
| `rows_deleted` | INTEGER | `NOT NULL`. 0 for a seed on a new volume. |
| `rows_inserted` | INTEGER | `NOT NULL` |

## Indexes

| Index | On | Used by |
| --- | --- | --- |
| `inspections_inspection_date_idx` | `inspection_date` | Inspection pages, the dashboard, refreshes |
| `inspections_date_establishment_status_idx` | `inspection_date`, `establishment_id`, `establishment_status` | The dashboard's top four panels |
| `inspections_establishment_id_idx` | `establishment_id` | The restaurant page |
| `establishment_search_name_trgm_idx` | `establishment_name`, trigrams | Search |
| `establishment_search_address_trgm_idx` | `establishment_address`, trigrams | Search |
| `inspections_establishment_name_trgm_idx`, `inspections_establishment_address_trgm_idx` | The same columns on `inspections` | Nothing now. Kept so that a rollback works |

A trigram index lets Postgres find a word in the middle of a text without reading every row. It needs words of 3 characters or more.

## Roles and grants

| Role | Used by | `inspections`, `load_log` | `establishment_search` | Limits |
| --- | --- | --- | --- | --- |
| `dsv_admin` (`DSV_DB_USER`) | `deploy.sh`, for the schema and migrations | Owner | Owner | None |
| `dinesafe_migrator` | `dsv-pipeline` | Select, insert, delete | Select, insert, delete | None |
| `dinesafe_app` | `dsv-app` | Select | Select | Queries stop after 10 seconds |
| `dinesafe_grafana` | `dsv-analytics` | Select | None | Queries stop after 10 seconds, 10 connections |

- No role but the admin can create temporary tables or large objects.
- Passwords come from Key Vault. `src/dsv-db/set-passwords.sh` sets them on every deploy and load.

### Extra care for `dinesafe_grafana`

Visitors' dashboard queries run as this role, and a Postgres role can change its own password and settings. So:

| Protection | Where |
| --- | --- |
| Grafana signs in with no password, from its own fixed address only. A changed password can't lock it out | `src/dsv-db/pg_hba.conf`, VMs only |
| Its rights come from `PUBLIC`, so a change to the role can't break the dashboard | `src/dsv-db/migrations/004_grafana_role.sql` |
| Its settings are put back on every deploy and load, and every 5 minutes | The same migration, and `scripts/reset-grafana-role.sh` |

A dashboard query ends at the first of these limits:

| After | What stops it |
| --- | --- |
| 10 seconds | The role's `statement_timeout` |
| 30 seconds | nginx stops waiting, and Grafana cancels it |
| 1 to 6 minutes | `scripts/reset-grafana-role.sh`, on the VMs |

A deploy or a load also ends the running dashboard queries. A visitor who's loading the dashboard at that moment has to reload it.

## How the schema is created and changed

```mermaid
flowchart LR
    start(["Deploy or load"]) --> init["init.sql<br/>skipped if the<br/>roles exist"]
    init --> mig["Every migration,<br/>in order"]
    mig --> pw["Set the<br/>passwords"]
    pw --> load["Load the data"]
```

- Every migration runs every time, so each one must be safe to repeat.
- Each migration runs in one transaction, and there are no down migrations.
- `DSV_DB_NAME` and `DSV_DB_USER` are set in `deploy/<env>.env`.
- Don't change `PGDATA` in `docker-compose.yml`. It points to where the existing data is.
