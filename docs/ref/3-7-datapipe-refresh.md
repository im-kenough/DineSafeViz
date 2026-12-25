# Refresh pipeline

Replaces the recent rows of the `inspections` table with the newest recent file from the raw zone.

- Code: `load()` in `src/dsv-pipeline/pipeline.py`, and `refresh()` in `src/dsv-pipeline/loader.py`
- For what starts it, see [Load decision](3-1-data-architecture.md#load-decision).
- For why it replaces rows instead of adding them, see [About the data design](../explanations/data-design.md#why-a-refresh-replaces-a-whole-window).

## The recent window

```text
2001                                 cutoff                          today
 │◀────────── historical rows ─────────▶│◀──────── recent window ───────▶│
   Loaded by a seed. Never changed        Deleted and loaded again
   by a refresh.                          on every refresh.
```

The *cutoff* is the first inspection date in the recent file, which is November 10, 2023 today. If Toronto drops older rows from the file, the cutoff moves, and the rows before it stay as they were.

## Flow

Everything happens in one transaction. Visitors see the old rows until it commits.

```mermaid
flowchart LR
    scan["Read the recent CSV:<br/>find the cutoff<br/>and duplicates"] --> del["Delete rows from<br/>the cutoff on"]
    del --> check{"Safety<br/>checks OK?"}
    check -- no --> undo(["Undo<br/>everything"])
    check -- yes --> copy["Load the<br/>recent CSV"]
    copy --> search["Rebuild the<br/>search table"]
    search --> commit(["Log it,<br/>commit"])
```

Recent rows with no date are deleted and loaded again too.

## Safety checks

A refresh stops, and changes nothing, if the recent file's first date looks wrong:

| It would delete | Limit |
| --- | --- |
| More rows than the file has | Over twice as many |
| Historical rows that the file doesn't replace | Over twice as many as the file has for those days |
| Rows on days that the file doesn't cover | Over 500 |

## A scheduled run, step by step

```mermaid
sequenceDiagram
    autonumber
    participant T as Timer
    participant S as pipeline.sh
    participant P as dsv-pipeline
    participant B as Raw zone
    participant D as Postgres
    T->>S: run
    S->>S: Get a storage token, apply migrations
    S->>P: Start the container
    P->>B: Ingest new files
    P->>D: Take the load lock
    P->>D: What was loaded last?
    alt Already current
        P->>D: Release the lock
    else New file
        P->>B: Download it
        P->>D: Delete, load, log, commit
    end
    P->>B: Is the newest data under 10 days old?
    P-->>S: Exit 0 or 1
    S->>S: Delete the token
```

## Good to know

- New rows show on the inspection pages at once. The home page totals and the list of quarters can lag by [up to an hour](3-8-data-inspect-reports.md#stats-cache).
- A refresh rewrites about 118,000 rows. Postgres reuses the old rows' space.
- Rows get a new `id` on each refresh, so don't store or link to it.
