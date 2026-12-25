# Ingest pipeline

Copies new files from Toronto Open Data to the raw zone, the Azure Blob container `dinesafe`. It never touches Postgres.

- Code: `ingest()` in `src/dsv-pipeline/data.py`
- For commands, environments and access, see [Data architecture](3-1-data-architecture.md).

## Flow

```mermaid
flowchart TB
    start(["ingest"]) --> ask["Ask Toronto when<br/>the files changed"]
    ask --> newer{"Newer recent file,<br/>or no historical<br/>folder?"}
    newer -- no --> done(["Done:<br/>no new data"])
    newer -- yes --> dl["Download"]
    dl --> val{"Files OK?"}
    val -- no --> fail(["Fail: nothing<br/>uploaded"])
    val -- yes --> up["Upload to<br/>new folders"]
    up --> prune["Keep the newest<br/>30 recent folders"]
```

## What it downloads

| File | When |
| --- | --- |
| Recent CSV | Toronto's `last_modified` is newer than the newest one stored, there's none stored, or `--force` |
| Historical ZIP | There's no complete historical folder, or `--historical` |

It finds each file by its exact name and format, and stops if there isn't exactly one. It downloads only over HTTPS from Toronto's own server, and follows no redirects.

## Checks before an upload

If any check fails, nothing is uploaded.

| Check | Rule |
| --- | --- |
| Complete download | Every byte the server announced has arrived |
| Size | At most 256 MiB per file |
| Encoding | UTF-8 or Windows-1252 |
| Columns | Every mapped column is there |
| Rows | At least 50,000 in the recent file, and 1,000 in each historical file |
| Historical years | The ZIP has every file that the last complete folder has |
| Date | Toronto's `last_modified` is readable, and at most a day ahead |

It doesn't check the values inside the rows.

If the recent file is identical to the newest one stored, it isn't uploaded again. Only the stored date moves forward.

## Raw zone layout

```text
dinesafe/
├── recent/
│   ├── 20261009T113005Z/Dinesafe.csv
│   └── 20261012T113012Z/Dinesafe.csv    ← the newest is last by name
└── historical/
    └── 20261005T140211Z/
        ├── dinesafe_hist_2001.csv … dinesafe_hist_2023.csv
        └── _SUCCESS                     ← written last. Without it, the folder is ignored
```

- A folder is named after the time the ingest started, in UTC.
- Files are never overwritten.
- Each recent file has a `source_last_modified` tag with Toronto's date.

## Retention

| Data | Kept |
| --- | --- |
| Recent folders | Newest 30, about 1.4 GB in total |
| Historical folders | All |
| Deleted files | 7 more days, through soft delete |
| Older versions of a file | 30 days |
