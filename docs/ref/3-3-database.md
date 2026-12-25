## Database schema

`src/dsv-db/init.sql` and the migrations in `src/dsv-db/migrations/` define
three tables in the `public` schema of the `dinesafe` database. No foreign key
links them.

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

### `inspections`

One row per infraction, about 514,000 rows. Denormalized: establishment
fields repeat on every row. About 198 MB on disk after a fresh load: 122 MB
table, 76 MB indexes (December 24, 2026). Refreshes add free space inside the
files: about 272 MB after two.

In the **Read by** column, *dashboard* means the inspections dashboard
(Grafana).

| Column                     | Type             | `NULL` when                        | Read by                     |
| -------------------------- | ---------------- | ---------------------------------- | --------------------------- |
| `id`                       | SERIAL PK        | Never                              | —                           |
| `establishment_id`         | TEXT             | Never                              | App, stats, dashboard       |
| `inspection_id`            | TEXT             | Recent rows                        | —                           |
| `establishment_name`       | TEXT             | Never                              | App                         |
| `establishment_type`       | TEXT             | Recent rows                        | App, dashboard              |
| `establishment_address`    | TEXT             | Never                              | App (sort tiebreak)         |
| `infraction_details`       | TEXT             | Clean inspection                   | App, dashboard              |
| `infraction_category`      | TEXT             | Historical rows, clean inspection  | App, dashboard              |
| `inspection_date`          | DATE             | Never                              | App, stats, dashboard       |
| `severity`                 | TEXT             | Clean inspection                   | App, dashboard              |
| `action`                   | TEXT             | Recent rows, clean inspection      | App                         |
| `outcome`                  | TEXT             | No prosecution (about 99% of rows) | App                         |
| `outcome_date`             | TEXT             | Historical rows, no outcome        | App                         |
| `amount_fined`             | TEXT             | No fine                            | App                         |
| `latitude`, `longitude`    | DOUBLE PRECISION | Never                              | —                           |
| `unique_id`                | TEXT             | Historical rows                    | —                           |
| `establishment_status`     | TEXT             | Never                              | App, dashboard              |
| `min_inspections_per_year` | TEXT             | Recent rows                        | —                           |
| `street`                   | TEXT             | Never                              | App                         |
| `unit`                     | TEXT             | No unit found (about 78% of rows)  | App                         |
| `postal_code`              | TEXT             | Historical rows, recent `None`     | App                         |

- "Never" is observed in the data, not enforced: every column except `id` is
  nullable.
- App = `_fetch_inspections()`. Stats = `_get_home_stats()`.
- `unique_id` is `NULL` for every historical row, so `unique_id IS NULL`
  selects the historical era.
- Loads insert each CSV's rows in `inspection_date` order (`bulk_insert()`), so
  one month's rows sit close together on disk and `/inspections` reads few
  pages. Rows loaded before December 2026 keep their old order until a refresh
  or a seed loads them again.

### `establishment_search`

A small copy of what search needs, about 38,000 rows for 36,000
establishments. Migration `007_establishment_search.sql` creates it. Only
`/search` reads it.

- One row for each name and address an establishment has had, from its dated
  rows in `inspections`:
  - `establishment_name` to `postal_code`: what search matches
  - the columns after them: the establishment's latest details and totals, the
    same on each of its rows
- `latitude` and `longitude` come from the newest row that has usable ones.
  They're `NULL` if there is none.
- `rebuild_establishment_search()` empties and refills the table, in about 3
  seconds. Two things call it:
  - every seed and refresh, in the load's own transaction
  - migration 007, only when the table is empty

### `load_log`

One row per successful seed or refresh. The newest row records what's loaded.

| Column            | Type        | Notes                                                           |
| ----------------- | ----------- | --------------------------------------------------------------- |
| `id`              | SERIAL PK   | Newest row = highest `id`                                       |
| `loaded_at`       | TIMESTAMPTZ | `NOT NULL`, defaults to `now()`                                 |
| `kind`            | TEXT        | `NOT NULL`, `CHECK (kind IN ('seed', 'refresh'))`               |
| `recent_path`     | TEXT        | `NOT NULL`. For example, `recent/20261012T113012Z/Dinesafe.csv` |
| `historical_path` | TEXT        | Seed only. For example, `historical/20261005T140211Z/`          |
| `rows_deleted`    | INTEGER     | `NOT NULL`. 0 for a seed on a new volume.                       |
| `rows_inserted`   | INTEGER     | `NOT NULL`                                                      |

- The load step reads the newest `recent_path` and the newest seed's
  `historical_path` to pick seed, refresh, or skip. See
  [Load decision](datapipe-refresh.md#load-decision).

### Indexes and constraints

The schema has five secondary indexes and no data constraints on
`inspections`. Migration `002_search_indexes.sql` adds three of them and
the `pg_trgm` extension they use. Migration `006_dashboard_index.sql` adds
one. Migration `007_establishment_search.sql` adds two on
`establishment_search`.

- `inspections_inspection_date_idx` on `inspection_date`. Every app,
  refresh, and inspections dashboard (Grafana) query filters on it.
- `inspections_date_establishment_status_idx` on `inspection_date`,
  `establishment_id` and `establishment_status`, 16 MB. It holds every column
  the dashboard's top four panels read, so over 15 years they read the index
  and not the table. Without it they hit the 10-second limit.
  - It depends on vacuuming: until autovacuum runs after a refresh, Postgres
    checks the table for the new rows.
- `establishment_search_name_trgm_idx` and
  `establishment_search_address_trgm_idx`: GIN trigram indexes on
  `establishment_name` and `establishment_address`. They let search's
  `ILIKE '%word%'` skip the full-table scan. Words shorter than 3
  characters can't use them, so search ignores those words.
- `inspections_establishment_name_trgm_idx` and
  `inspections_establishment_address_trgm_idx`: the same on `inspections`. The
  app no longer uses them. A rollback to an older version does.
- `inspections_establishment_id_idx` on `establishment_id`. The restaurant page
  (`/establishment/<id>`) reads all of a restaurant's rows by ID.
- Primary keys on both `id` columns. No unique, `NOT NULL`, or `CHECK`
  constraints on `inspections`.
- `establishment_search` has no primary key.

For how search uses these indexes, see [Restaurant search](3-11-search.md).

### Roles and grants

Four roles. The pipeline and readers never use the superuser.

| Role                                   | `inspections`, `load_log`    | Other                                                                             |
| -------------------------------------- | ---------------------------- | --------------------------------------------------------------------------------- |
| Superuser (`DSV_DB_USER`, `dsv_admin`) | Owner                        | Runs `init.sql` and every migration.                                              |
| `dinesafe_migrator`                    | `SELECT`, `INSERT`, `DELETE` | `USAGE` on both sequences. No `UPDATE`, `TRUNCATE`, `CREATE`, or `DROP`.          |
| `dinesafe_app`                         | `SELECT`                     | `statement_timeout = 10s`. Default privileges grant it `SELECT` on future tables. |
| `dinesafe_grafana`                     | `SELECT`, through `PUBLIC`   | Grafana's role. `statement_timeout = 10s`, 10 connections. Can't see the app's query text. |

- `establishment_search`: `dinesafe_migrator` and `dinesafe_app` have the same
  rights as on the other two tables. `dinesafe_grafana` can't read it.
- `migrations/005` takes away rights Postgres gives every role by default:
  temporary tables, large objects, and advisory locks. Only
  `dinesafe_migrator` gets back the locks that loads use.
- On the VMs, `src/dsv-db/pg_hba.conf` lets `dinesafe_grafana` in without a
  password, from Grafana's fixed address only. A role can change its own
  password, and this way that can't break the dashboard.
- `PUBLIC` means every role. `migrations/004` lets it read `inspections` and `load_log`, and gives
  `dinesafe_grafana` no rights of its own. So a change to that role's rights
  can't break the dashboard, or block a deploy or load.
- Grafana holds 5 connections. The limit is 10 because it opens new ones before
  the old ones have closed.
- A role can also change its own stored settings. Two things put
  `dinesafe_grafana`'s back:
  - `migrations/004`, on every deploy and load
  - `scripts/reset-grafana-role.sh`, every 5 minutes on the VMs
    (`dsv-grafana-role-reset.timer`). It logs a warning if they had changed.
- `migrations/004` and `set-passwords.sh` first end the dashboard's running
  queries, so none can block a deploy or load. The timer does the same when it
  puts settings back. A dashboard that is loading at that moment needs a reload.
- Time limits for a dashboard query:
  - 10 seconds: the default
  - 30 seconds: nginx stops waiting, and Grafana cancels the query
  - about 6 minutes: a query that is still running after 1 minute is ended by the
    next run of `scripts/reset-grafana-role.sh` (VMs only)
- `dinesafe_grafana` on an existing volume: `migrations/004` creates it with no
  password, then the same deploy sets it.

### Schema lifecycle

Deploys create the schema and keep it current.

1. On the first start of an empty `dsv-db-data` volume, the Postgres image
   creates an empty database.
2. On every deploy, `deploy.sh` applies `init.sql`, then each
   `src/dsv-db/migrations/*.sql`, as the superuser, before the load.
   `init.sql` stops at once if the roles exist. Every load applies them too, so
   every migration must be idempotent.
3. `deploy.sh` then runs `set-passwords.sh`.
4. The load step fills the tables. See [Seed pipeline](datapipe-seed.md).

- `DSV_DB_NAME` must be `dinesafe`, because `init.sql` grants on that name.
- `set-passwords.sh` runs on every deploy. A password changed in Key Vault takes effect on the next deploy.
- `PGDATA` in `docker-compose.yml` is the folder that the `postgres` image used
  before the hardened one. Both images open the same database, so a deploy or a
  rollback between them keeps the data. Don't change it.
