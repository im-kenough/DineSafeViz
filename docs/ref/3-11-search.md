# Restaurant search

This page explains restaurant search: what it must do, and how it reads the
`establishment_search` table to do it. For the tables themselves, see
[Database schema](3-3-database.md).

## Requirements

Search answers one question: "Is this place safe?" You type part of a
restaurant's name or address, pick a match, and see every inspection it has
had.

| Requirement     | How search meets it                                                                             |
| --------------- | ----------------------------------------------------------------------------------------------- |
| One-step lookup | One search box: in the nav on every page but home, and larger in the home page Search card.     |
| Full history    | Each result shows the latest result and links to the restaurant's inspection history.           |
| Simple          | Plain `GET` forms and server-rendered pages. No JavaScript, new packages, or new services.      |
| Fast            | Target: under 50 ms of database time for a typical search, on about 38,000 rows.                |
| Safe            | Read-only `dinesafe_app` with a 10-second timeout. Input is capped and sent only as parameters. |

Search doesn't do search as you type, fuzzy matching, or filters. Each can
be added later without changing this design.

## Pages

Search adds two pages to the Flask app. Both reuse the existing styles, error
pages, and database connection pool.

| Route                               | Shows                                                                                                                       | Database work                                                                                                                                   |
| ----------------------------------- | --------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| `/search?q=pizza&page=2`            | The number of matching restaurants, and one page of 50 of them, each with its latest result, address, and inspection count. | A page query, only when `q` has a word of 3 or more characters. Page 1 with matches adds the map query; a page past the end adds a count query. |
| `/establishment/<establishment_id>` | Every inspection for one establishment ID, newest first, in the `/inspections` day boxes.                                   | One lookup by ID. A malformed ID returns 404 without a query.                                                                                   |

On `/inspections`, each restaurant name links to its restaurant page.

```mermaid
flowchart LR
    box["Search box<br/>(nav, home)"] -- "GET ?q=" --> search["/search"]
    search -- "result link" --> est["/establishment/id"]
    browse["/inspections<br/>name link"] --> est
    search --> small[("establishment_search<br/>+ search indexes")]
    est --> db[("inspections")]
    db -- "rebuilt with every load" --> small
```

## How search uses the schema

Search reads one small table, `establishment_search`, and never `inspections`.
The pipeline rebuilds it with every load, in the same transaction.

- Why: `inspections` is 122 MB. On a small VM with a cold cache, a search that
  read it could pass the 10-second limit and show an error.
- On a copy of the real data (December 25, 2026), the page query for `pizza`
  reads 648 pages of 8 KB. It read 18,350 from `inspections`.

### One row per name and address

`inspections` has one row per infraction. `establishment_search` has one row for
each name and address a restaurant has had:

- An old name or address still finds the restaurant. The result shows its latest
  ones.
- Every search word must match the same row, so a word from an old name and a word
  from a new address don't match together.
- Rows in `inspections` with no `inspection_date` are left out.

The rebuild groups rows like this:

- **A restaurant** is one `establishment_id`.
- **An inspection** is one `(establishment_id, inspection_date)` pair. The
  home stats and the dashboard count it the same way.

| Column                                | Search uses it to                                                    |
| ------------------------------------- | -------------------------------------------------------------------- |
| `establishment_id`                    | Group rows into one result, and build the restaurant page URL.       |
| `establishment_name`                  | Match words.                                                         |
| `establishment_address`               | Match words.                                                         |
| `street`, `unit`, `postal_code`       | Check that an address match isn't just the `None` placeholder.       |
| `latest_name`                         | Show the name, and rank results.                                     |
| `latest_street`, `latest_unit`        | Show the address on the result card.                                 |
| `latest_status`                       | Color the result card with the latest result.                        |
| `last_inspected`, `first_inspected`   | Show the dates, and rank results.                                    |
| `inspection_count`                    | Show how many inspections there are.                                 |
| `establishment_type`                  | Show the type when any row has one. Rows from 2023 onward have none. |
| `latitude`, `longitude`               | Place the map pin.                                                   |

### From query to words

The app turns `q` into search words before it touches the database (the
`/search` route and `search_terms()` in `src/dsv-app/app.py`):

1. Replace control characters with spaces, cut the query to 100 characters,
   lowercase it, and split it on whitespace.
2. Drop duplicate words and words shorter than 3 characters. Keep the first
   5.
3. Escape `\`, `%`, and `_` in each word so they match literally, then wrap
   it in `%...%` for `ILIKE` (`like_pattern()`).

For example, `Pizza Queen St` becomes `pizza` and `queen`. A restaurant
matches when one of its rows has every word, each in the name or the
address.

The `page` parameter picks which 50 results to show (`parse_page()`). It
must be plain ASCII digits. A missing, empty, or `0` page, or anything else
(for example, `-1`, `+2`, `1.5`, or `²`), shows page 1.

### The total

The results heading shows how many restaurants match, for example
`157 restaurants`. The total also sets the page count: 50 per page, rounded
up. The app reads it from the search query below, so most searches need no
separate count (`_search_establishments()`):

- **Page with results:** every row carries `total`, so the app reads it from
  the first row. The rows and the total come from one statement, so they
  always agree.
- **Page 1 with no rows:** nothing matches, so the total is 0. No more queries.
- **Later page with no rows:** the page is past the end. The app runs the
  count query, `_SEARCH_COUNT_QUERY`, as a fallback. It counts the matching
  restaurants with `COUNT(DISTINCT establishment_id)`, using the same `WHERE`
  as the `matches` step below. The heading shows the full total, with a link back
  to page 1.
- **Huge `page`:** an `OFFSET` past Postgres' `bigint` would be an error, so
  the app skips the search query and runs only the count query. A huge
  `page` never reaches Postgres as an `OFFSET`.

### The search query

One SQL statement, `_SEARCH_QUERY`, fetches one page in two steps:

1. **`matches`:** find the rows where every word is in the name or the address,
   and keep one per `establishment_id`. The trigram indexes find the rows. Any
   matching row will do, because the latest details and the totals are the same
   on all of a restaurant's rows.
2. **The page:** sort the matches, skip the earlier pages, and keep the
   next 50 (`LIMIT 50 OFFSET (page - 1) * 50`). Names that start with the first
   word sort first, then the most recently inspected, then name and ID.
   Before the limit, `COUNT(*) OVER ()` counts every match into `total`.

The limit and offset are query parameters, like the words.

The SQL text never contains user input. `psycopg2.sql` repeats one fixed
`WHERE` fragment per word, and each word goes in as a query parameter.

### Pager

When there's more than one page, a pager below the results links to the
other pages. It's plain links, server-rendered, with no JavaScript:

- A previous arrow (`‹`) and a next arrow (`›`). On the first or last page,
  the arrow is shown but isn't a link.
- The first page, the last page, and the pages next to the current one
  (`page_window()`). An ellipsis (`…`) stands in for a run of two or more
  pages; a single hidden page is shown instead.
- The current page, highlighted and not a link.

Each link keeps `q`, for example `/search?q=burger+king&page=2`. A page past
the end shows the total, "No results on page 9.", and a link to page 1.

### Indexes

Migration `src/dsv-db/migrations/002_search_indexes.sql` adds the `pg_trgm`
extension and the restaurant page's index. `007_establishment_search.sql` adds the
search table and its two indexes. `scripts/deploy.sh` and `scripts/pipeline.sh`
apply both before each load. After the load, `deploy.sh` reads the search table
and its indexes into memory (`warm_search_cache()`).

| Index                                   | Type                                   | Makes this fast                                          |
| --------------------------------------- | -------------------------------------- | -------------------------------------------------------- |
| `establishment_search_name_trgm_idx`    | GIN trigram on `establishment_name`    | `ILIKE '%word%'` on names                                |
| `establishment_search_address_trgm_idx` | GIN trigram on `establishment_address` | `ILIKE '%word%'` on addresses                            |
| `inspections_establishment_id_idx`      | B-tree on `establishment_id`           | Reading all of one restaurant's rows, for its own page   |

A trigram is a run of 3 characters. A trigram index records which rows
contain each trigram, so Postgres finds `%pizza%` without reading every row.
A word shorter than 3 characters gives the index no trigram to look up, so
search drops it.

### Known limitation: two IDs per restaurant

The city moved to new establishment IDs in 2023. The table doesn't store the
old-to-new mapping, so a restaurant open before and after 2023 can appear as
two results. Each result's first and latest dates tell them apart.

## Map

The results page shows a map of Toronto above the list, with one pin for
every matching restaurant, not just the current page. It uses Leaflet 1.9.4,
vendored in `src/dsv-app/static/vendor/leaflet/`.

- **Pins:** the map query matches the same IDs as the list and sorts them the
  same way. The location comes from the restaurant's newest row that has
  coordinates. A restaurant with none gets no pin. It returns up to
  `SEARCH_MAP_LIMIT` (1,000) pins. Past that, a note under the map says how
  many are shown.
- **Data:** the route writes the pins into the page as a JSON block
  (`{{ map_pins | tojson }}`). There's no map endpoint. `static/map.js`
  builds the map and the popups from that block.
- **Later pages:** the map query runs on page 1 only. Page 2 and later send
  an empty JSON block, so each later page saves one query.
  - On page 1, `map.js` saves the pins in the browser's `sessionStorage`
    under `map-pins:<q>` (the key comes from the map's `data-pins-key`).
  - On later pages, it loads the pins from that key and shows the same map.
  - A later page opened directly (new tab, bookmark) has nothing stored, so
    it shows no map. The list still works.
  - The pins stay in that browser tab. Nothing new goes to the server.
- **Tiles:** visitors' browsers fetch map tiles from
  `tile.openstreetmap.org`, following the OpenStreetMap tile usage policy.
  OpenStreetMap sees the visitor's IP address and which part of the map
  they view. The server makes no outbound requests for maps.
- **Without JavaScript:** the map container stays hidden on every page,
  nothing is saved to `sessionStorage`, and the list works as before.

The restaurant page shows a map with one pin, at most a third of the screen
tall, from the newest row that has coordinates.

## Code map

The feature lives in these files.

| File                                           | Role                                                                                                                                                                                                                                                                  |
| ---------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `src/dsv-db/migrations/002_search_indexes.sql` | The extension and the restaurant page's index. Its two trigram indexes on `inspections` stay for rollbacks.                                                                                                                                                           |
| `src/dsv-db/migrations/007_establishment_search.sql` | The search table, its indexes, and `rebuild_establishment_search()`.                                                                                                                                                                                                  |
| `src/dsv-pipeline/loader.py`                   | `rebuild_search()` refills the search table in every load.                                                                                                                                                                                                            |
| `src/dsv-app/app.py`                           | `search_terms()`, `like_pattern()`, `search_count_query()`, `search_query()`, `search_map_query()`, `map_pin()`, `parse_page()`, `page_window()`, `_search_establishments()`, `_fetch_establishment()`, `build_history()`, `establishment_pin()`, and the two routes. |
| `src/dsv-app/templates/_search.html`           | The search form, shared by the nav and the home Search card.                                                                                                                                                                                                          |
| `src/dsv-app/templates/search.html`            | The results page.                                                                                                                                                                                                                                                     |
| `src/dsv-app/templates/establishment.html`     | The restaurant page.                                                                                                                                                                                                                                                  |
| `tests/test_search_sql.py`                     | Runs the count and search queries against the real Postgres image.                                                                                                                                                                                                    |
| `src/dsv-app/templates/_map.html`              | The map container (with `data-pins-key` on search pages), its JSON block, and the Leaflet tags.                                                                                                                                                                       |
| `src/dsv-app/static/map.js`                    | Builds the map, pins, and popups. Saves page 1 pins to `sessionStorage` and loads them on later pages.                                                                                                                                                                |
| `src/dsv-app/static/vendor/leaflet/`           | Leaflet 1.9.4, pinned by checksum in `SOURCE.md`.                                                                                                                                                                                                                     |
| `tests/test_search_map_sql.py`                 | Runs the map query against the real Postgres image.                                                                                                                                                                                                                   |
