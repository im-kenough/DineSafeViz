# Record the README GIFs

Gotchas from recording the three GIFs in the root README, and how to make the
next run smoother.

- First recorded: 2026-12-24, on stg01 ([#103](https://github.com/im-kenough/DineSafeViz/issues/103), [#601](https://github.com/im-kenough/DineSafeViz/pull/601))
- Files: `docs/img/root-readme/` (`search.gif`, `dashboard.gif`, `inspections.gif`)

## How they were made

1. A Playwright script drove headless Chromium at 1100x700, one tour per GIF.
2. Chromium's screencast saved each changed frame as a PNG with its time.
3. `ffmpeg` joined the frames into a GIF: 10 frames per second, 128 colours.

- Tools: the browser-test venv (`~/.cache/dsv-e2e/venv`, built by `make dsv-e2e`) and `ffmpeg`.
- The Cloudflare analytics beacon was blocked, so recording didn't count as visits.

## Before you record

- stg01 is on. It's deallocated nightly: [start it](../deploy/vm-power.md).
- No deploy to stg is running (every merge to `main` starts one).
- `https://stg01.dinesafeviz.com/readyz` answers `ok`.
- Load the dashboard once with the last 15 years, to warm the database cache.
  - It helps, but doesn't guarantee a clean take.

## Gotchas

### The site (stg01)

| What happened | Cause | What to do |
|---|---|---|
| Dashboard panels show errors, 0 or "No data" with 15 years picked. 4 of 7 loads failed | Queries hit the 10-second `statement_timeout` on Grafana's database role | Retry until a take has no HTTP errors |
| Home page answered 502 once | Not found. 60 requests right after were all 200 | Throw the take away and rerun |
| Home page loaded once without its CSS | Not found | Same |
| Dashboard's time picker didn't appear within 60 seconds, once | Not found | Same |

### The recording script

| What happened | Cause | What to do |
|---|---|---|
| Clicking a map pin did nothing | Pins are painted on a canvas, so there's no element to click. The spot worked out from latitude and longitude was about 30 px off | Find the pin's colour on the canvas nearest that spot, and click its centre |
| The pin was below the map's edge | City hall sits low on the map after zooming in | Drag the map up first. Pause before letting go, or it glides on |
| Couldn't find the time picker's "From" box | On a narrow page, Grafana hides it under "Absolute time range" | Record at 1100 px wide |
| No 15-year option in the time picker | Grafana's list stops at 5 years | Type `now-15y` in "From" |
| The GIF showed old numbers under "Last 15 years" | Panels keep the old data until the new data arrives | Wait for the total to change and the loading bars to go |
| The dashboard GIF ended on empty panels | Grafana loads lower panels only when you scroll to them | Stop scrolling at the first two charts |
| No mouse pointer in the frames | Headless Chromium doesn't draw one | Add a fake pointer to the page |

### The GIF files

- Maps make big files: `search.gif` is 6.4 MB, `dashboard.gif` is 0.4 MB.
- Every re-recording stays in Git history for good. Commit only the final take.
- The dashboard GIF's loading waits are shortened to about 1 second each. The real page is slower.

## Make the next run smoother

Suggestions, most useful first. None are done yet.

1. **Make the 15-year dashboard queries faster.**
   - It fixes the most common failed take, and visitors hit the same errors.
2. **Commit the recording script**, with a `make` target.
   - Today it isn't in the repo, so the next run starts from zero.
   - Have it reject any take with an HTTP error and retry a few times by itself.
3. **Record on a local stack** (`make dsv-snapshot` data) instead of stg01.
   - No nightly shutdown, deploys or Cloudflare in the way.
   - Check first that the 15-year queries are fast enough there.
4. **Shrink `search.gif`**: fewer frames per second, fewer colours or a smaller size.
