# About the data design

Why DineSafeViz stores and loads its data the way it does. For the facts, see [Data architecture](../ref/3-1-data-architecture.md).

## Why there's a raw zone

The pipeline could load Toronto's files straight into Postgres. Instead, it first stores an exact copy of each file in Azure Blob Storage, called the raw zone.

- **It's the backup.** Postgres has none of its own. A lost database is rebuilt from the raw zone in under a minute.
- **Deploys don't depend on Toronto.** A deploy loads from the raw zone, so it works while Toronto Open Data is down.
- **Dev gets real data** from stg's raw zone, without another copy to look after.

## Why there are two layers, not three

The design follows the [medallion architecture](https://learn.microsoft.com/azure/databricks/lakehouse/medallion): bronze for raw data, silver for clean data, gold for ready-made summaries.

```mermaid
flowchart LR
    toronto["Toronto<br/>Open Data"] --> bronze[("<b>Bronze</b><br/>raw CSVs<br/>in Blob")]
    bronze --> silver[("<b>Silver</b><br/>clean rows<br/>in Postgres")]
    silver -. "worked out<br/>per page view" .-> gold["<b>Gold</b><br/>pages and<br/>charts"]
```

There's no stored gold layer. At about half a million rows, Postgres can work out most summaries on each page view. Search is the exception: it was too slow on a small VM, so each load also builds a small search table.

## Why a refresh replaces a whole window

Toronto's recent file covers November 2023 to today. A refresh deletes every row in that window and loads the file again, instead of adding only new rows.

- Toronto corrects and backfills old inspections, sometimes by years. Adding only new rows would miss that.
- The file has no stable key or order, so rows can't be matched one by one.

The cost is about 120,000 rows rewritten on each refresh, which takes seconds.

## Why a load is all or nothing

Each load is one transaction. Visitors see the old data until it's complete, and any failure leaves the old data in place. A lock makes loads take turns, so a deploy and the timer can't both load at once.

The same thinking is behind the safety checks. One mistyped date in Toronto's file could make a refresh delete years of history, so a load stops when it would remove far more rows than it adds.

## Trade-offs

- **A changed transform doesn't reach old rows.** A refresh touches only the recent window. After such a change, [rebuild every row](../how-to/data/refresh-the-data.md#force-a-load).
- **Migrations only go forward.** After a rollback, the older code runs on the newer schema, so migrations must stay compatible with the last version.
- **Bad values can get in.** The pipeline checks columns, row counts and dates, but not what the values say.
- **Environments can differ.** Stg and prod download on their own. Before you compare them, check [what each one loaded](../how-to/data/refresh-the-data.md#see-whats-loaded).
- **Losing the storage account loses the backup.** Azure keeps deleted files for 7 days, but there's no copy elsewhere. Most of it can be downloaded from Toronto again.
