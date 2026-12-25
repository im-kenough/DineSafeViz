# Seed pipeline

Rebuilds every row of the `inspections` table from the raw zone.

- Code: `load()` in `src/dsv-pipeline/pipeline.py`, and `seed()` in `src/dsv-pipeline/loader.py`
- For what starts it, see [Load decision](3-1-data-architecture.md#load-decision).

## What it needs

| In the raw zone | If it's missing |
| --- | --- |
| At least one `recent/` folder | The load fails: `recent/ is empty` |
| A complete `historical/` folder, with `_SUCCESS` | The load fails: `historical/ has no complete folder` |

It reads the newest of each.

## Flow

Everything happens in one transaction. If anything fails, the table keeps the rows it had.

```mermaid
flowchart LR
    scan["Read the recent CSV:<br/>find its first date<br/>and duplicates"] --> del["Delete<br/>every row"]
    del --> hist["Load each<br/>historical CSV, up to<br/>that first date"]
    hist --> recent["Load the<br/>recent CSV"]
    recent --> check{"Safety<br/>checks OK?"}
    check -- no --> undo(["Undo<br/>everything"])
    check -- yes --> search["Rebuild the<br/>search table"]
    search --> commit(["Log it,<br/>commit"])
```

- The recent file's first date is the *cutoff*. Historical rows from that date on are dropped, because the recent file covers them.
- Each file's rows go in by date, so rows of the same month are close together on disk.
- For what happens to each row, see [Data mapping](3-4-data-mapping.md).

## Safety checks

A seed stops, and changes nothing, if:

| It finds | Likely cause |
| --- | --- |
| A year that had 1,000 rows or more would lose over half of them | The newest historical folder is incomplete |
| The recent file has under half as many rows as were dropped, for the same days | The recent file's first date is wrong |
| Over 500 dropped rows are on days the recent file doesn't cover | The same |

After a failure, every later load fails too, until the raw zone is fixed. See [Fix a failed run](../how-to/data/refresh-the-data.md#fix-a-failed-run).

## Size

| Measure | Value |
| --- | --- |
| Rows, October 15, 2026 | 508,618: 390,835 historical and 117,783 recent |
| Time | About 24 seconds |
| Peak memory, December 25, 2026 | 133 MiB of the 256 MiB limit |
