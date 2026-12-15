# CI dataset for the browser tests

- `inspections.csv.gz`: a small sample of real rows from the `inspections` table.
  - CSV with a header, gzipped. Columns: the 21 `inspections` columns in `src/dsv-db/init.sql`, without `id`.
- Why: CI has no copy of the dev database (`make dsv-snapshot` keeps it on the workstation).
  - `make dsv-e2e-ci-dataset` (`scripts/e2e.sh run --ci-dataset`) loads this file into the throwaway stack instead.
  - Rows are real and unedited, so the tests see the same shapes as on the site.

## Source and licence

- Toronto Public Health, DineSafe inspection data, from City of Toronto Open Data.
- Licensed under the Open Government Licence – Toronto.
- Public open data, already shown on the site. Kept under 2 MB anyway: the full CSVs were purged from git history in Oct 2026.

## What's in it

- Taken: 2026-12-15, from the dev database.
- 9,729 rows, 747 establishments, inspection dates 2001-01-16 to 2026-11-26.
- Every row of each picked establishment:
  - the first 60 `establishment_id`s whose name contains "pizza" and that have a map pin (90 pizza places with a pin in total, more than one page of search results)
  - plus every establishment with `hashtext(establishment_id) % 50 = 0` (about 1 in 50), so every quarter has rows
- 258,352 bytes. `scripts/e2e.sh` refuses a sample over 2,097,152 bytes.

## Refresh it

1. Start the dev stack: `scripts/deploy.sh dev`
2. `make dsv-ci-dataset`
   - Same dev data gives the same bytes (`gzip -n`), so `git diff` only shows real data changes.
3. Update the numbers above, run `make dsv-e2e-ci-dataset`, then commit.
