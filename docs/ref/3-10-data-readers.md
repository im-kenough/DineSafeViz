# Data readers

What reads the inspection data, and how. For the tables, see [Database schema](3-3-database.md).

| Reader | Pages | Database role | Connections | Caches |
| --- | --- | --- | --- | --- |
| `dsv-app` | [Inspections](3-8-data-inspect-reports.md), [search](3-11-search.md), restaurant and home pages | `dinesafe_app` | Up to 4, kept open | Home page totals, for 1 hour |
| `dsv-analytics` | [Dashboard](3-9-data-inspect-analytics.md) | `dinesafe_grafana` | Up to 5, replaced every second | Nothing |

- Both can only read, and their queries stop after 10 seconds.
- Connections aren't encrypted. They stay on the VM's internal `backend` network.
- Nothing shows `load_log` on the site yet.

## How to count inspections

One row in `inspections` is one infraction, not one inspection. An inspection is one `(establishment_id, inspection_date)` pair.

| `establishment_id` | `inspection_date` | `severity` | `infraction_details` |
| --- | --- | --- | --- |
| `001Vo000013QjdPIAS` | 2026-04-21 | M - Minor | FAIL TO ENSURE EQUIPMENT SURFACE SANITIZED … |
| `001Vo000013QjdPIAS` | 2026-04-21 | M - Minor | FOOD PREMISE NOT MAINTAINED TO KEEP … |
| `10500438` | 2017-12-05 | `NULL` | `NULL` |

The first two rows are one inspection with two infractions. The third is a clean inspection.

So count like this, as the dashboard does. The app adds up `inspection_count` in `establishment_search`, which gives the same total:

```sql
SELECT COUNT(*) FROM (
  SELECT DISTINCT establishment_id, inspection_date FROM inspections
) v;
```

Don't count by `inspection_id`: recent rows don't have one.

## When Postgres is down

| Page | Shows |
| --- | --- |
| `/`, `/info` | The page, with totals only if they're cached |
| `/inspections`, `/search`, `/establishment/<id>` | An error page (500) |
| `/dashboard` | Grafana, with errors in its panels |
| `/readyz` | 503 |
| `/healthz` | `ok`, because it doesn't check the database |
