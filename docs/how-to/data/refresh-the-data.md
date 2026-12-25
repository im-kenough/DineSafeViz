# Refresh the data

Load new inspection data by hand, or check the timer that does it for you. Every VM loads new data on weekday mornings: see [Scheduled jobs](../../ref/7-schedules.md).

For how the pipeline works, see [Data architecture](../../ref/3-1-data-architecture.md).

## Refresh a VM now

On the VM:

1. Start the pipeline. It returns when the run ends:

   ```bash
   sudo systemctl start dsv-pipeline.service
   ```

1. Read what it did:

   ```bash
   journalctl -u dsv-pipeline.service -n 50 --no-pager
   ```

A failed run never breaks the site. It keeps serving the last good data.

## Refresh your dev stack

Dev loads from stg's storage. Sign in with `az login` as an account that can read it (`dsv-ops-stg01`), from an [allowed IP address](../iac/build-an-environment.md#update-your-home-ip-address). Then:

```bash
scripts/pipeline.sh dev load
```

## Force a load

On the VM, from `~/DineSafeViz`:

| To | Run |
| --- | --- |
| Load the newest file again | `scripts/pipeline.sh <env> load --force` |
| Download the newest file again | `scripts/pipeline.sh <env> ingest --force` |
| Rebuild every row, from 2001 on | `scripts/pipeline.sh <env> ingest --historical`, then `scripts/pipeline.sh <env> load` |

## Check the timer

```bash
systemctl list-timers dsv-pipeline.timer    # next and last run
systemctl status dsv-pipeline.service       # last result
```

If the timer is missing, install it from your workstation: `make dsv-vms env=<env>`.

## See what's loaded

On the VM, from `~/DineSafeViz`:

```bash
docker compose exec -T dsv-db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
SELECT loaded_at, kind, recent_path, rows_deleted, rows_inserted
FROM load_log ORDER BY id DESC LIMIT 5;
SQL
```

## Fix a failed run

| Message | Fix |
| --- | --- |
| `download from ... failed`, or `CKAN ...` | Toronto Open Data is down or changed. Try again later |
| `recent/ is empty` | `scripts/pipeline.sh <env> ingest`, then load again |
| `historical/ has no complete folder` | `scripts/pipeline.sh <env> ingest --historical`, then load again |
| `the newest data is from ..., more than 10 days old` | Check that [Toronto still publishes DineSafe](https://open.toronto.ca/dataset/dinesafe/). The load itself worked |
| `the seed would leave ... rows for <year>` | The newest `historical/` folder is incomplete. Delete it from the `dinesafe` container, then load again |
| `Its earliest date, ..., is probably wrong upstream` | Toronto published a bad date. Wait for a fixed file |
| `HTTP 403` | The VM can't reach storage. Check its role and the storage firewall |
