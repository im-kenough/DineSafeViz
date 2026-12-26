# Restaurant search

How `/search` finds restaurants. The code is in `src/dsv-app/app.py`, and the table is in `src/dsv-db/migrations/007_establishment_search.sql`.

```mermaid
flowchart LR
    box["Search box"] -- "?q=" --> search["/search<br/>list and map"]
    search -- "pick a result" --> est["/establishment/id<br/>full history"]
    browse["/inspections"] -- "pick a name" --> est
    search --> small[("establishment_search")]
    est --> db[("inspections")]
    db -- "rebuilt on every load" --> small
```

Search is a plain form and works without JavaScript. It has no search-as-you-type, spelling correction or filters.

## From query to words

1. Replace control characters with spaces, and cut the query to 100 characters.
1. Split it into words, in lowercase. Drop repeats and words under 3 characters.
1. Keep the first 5 words.

For example, `Pizza Queen St` becomes `pizza` and `queen`. If no words are left, the page shows a hint and doesn't query the database.

## What matches

Search reads `establishment_search`, which has one row for each name and address a restaurant has had.

- Every word must be in the same row, in the name or in the address.
- An old name or address still finds the restaurant, and the result shows the latest ones.
- The word `None`, which stands for a missing part of an address in the source data, is left out of this table, so it doesn't match.

User input is always a query parameter, never part of the SQL text.

## Order and pages

Results are sorted by:

1. names that start with the first word
1. most recently inspected
1. name

There are 50 per page. The same query returns the page and the total, so most searches need no separate count. A page past the end shows the total and a link to page 1.

## Map

The results page shows a map with a pin for every match, not just for the current page.

- It shows up to 1,000 pins. Over that, a note says how many are shown.
- A restaurant with no coordinates has no pin.
- Only page 1 queries the pins. The browser keeps them in `sessionStorage` for the other pages, so a later page opened in a new tab has no map.
- The visitor's browser gets the map tiles from OpenStreetMap, which sees the visitor's IP address and the area they view.
- Without JavaScript, the map stays hidden and the list still works.

## Speed

Each load rebuilds `establishment_search`, about 38,000 rows. Two trigram indexes find words in it without reading every row, which is why a word needs 3 characters. After a load, `deploy.sh` reads the table into memory, so the first searches are fast too.

For the limit on searches per visitor, see [Rules for public requests](2-app-architecture.md#rules-for-public-requests).

## Two IDs for one restaurant

The city changed its restaurant IDs in 2023, and the database doesn't store which old ID belongs to which new one. So a restaurant open before and after 2023 shows up as two results. Their first and latest dates tell them apart.

## Files

| File | Role |
| --- | --- |
| `src/dsv-app/app.py` | The routes and queries |
| `src/dsv-app/templates/_search.html` | The search box |
| `src/dsv-app/templates/search.html`, `src/dsv-app/templates/establishment.html` | The two pages |
| `src/dsv-app/templates/_map.html`, `src/dsv-app/static/map.js` | The map |
| `src/dsv-app/static/vendor/leaflet/` | Leaflet. Its version and checksums are in `SOURCE.md` |
| `tests/test_search_sql.py`, `tests/test_search_map_sql.py` | Tests of the queries on a real Postgres |
