# Inspection pages

How `/inspections` gets its data. The code is in `src/dsv-app/app.py`.

The page shows one quarter, but loads one month at a time.

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser
    participant A as dsv-app
    participant D as Postgres
    B->>A: /inspections?year=2026&q=3
    A->>D: Rows for September
    D-->>A: One row per infraction
    A->>A: Group and sort
    A-->>B: Page with September open
    B->>A: /inspections/month?year=2026&m=8, when you expand August
    A->>D: Rows for August
    A-->>B: August, as an HTML fragment
```

## Queries

| Function | Reads | For |
| --- | --- | --- |
| `_fetch_inspections()` | Rows between two dates | One month |
| `_fetch_establishment()` | Rows with one `establishment_id` | The restaurant page |
| `_get_home_stats()` | Count of inspections, first and last date | Home page totals, list of quarters |

## How rows become a page

1. `group_establishments()` makes one card per restaurant per day.
1. Infractions in a card are sorted by severity: crucial, significant, minor, then the rest.
1. `sort_rows()` sorts a day's cards: closed, conditional pass, pass, then the rest. Ties go by name, then address.
1. `build_days()` makes one box for every day, also for days with no inspections.

## In the browser

- A month has thousands of cards, so the browser draws only the ones near the screen (`content-visibility` in `static/style.css`).
- `static/restore.js` puts the reader back on the same card after Back or a reload.

## Quarters

- The menu lists every quarter from the first inspection to the last.
- An unknown `year` or `q` shows the latest quarter.
- An unknown month in `/inspections/month` gives a 404.

## Stats cache

`_get_home_stats()` adds up all of `establishment_search`, and every page needs the answer, so the app keeps it in memory.

| Situation | What happens |
| --- | --- |
| Normal | Kept for 1 hour, or until `dsv-app` restarts |
| The query fails | Pages assume 2001 to today, and try again after 30 seconds |
| The table is empty | Not kept. The next request tries again |

After a refresh, the totals can lag by up to an hour. When a new quarter starts, you can't open it until the cache updates.
