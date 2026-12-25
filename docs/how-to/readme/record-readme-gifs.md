# Record the README GIFs

Record the three GIFs in the root README again: `search.gif`, `dashboard.gif` and `inspections.gif`, in `docs/img/root-readme/`.

They were first made on December 24, 2026, on `stg01`. The recording script isn't in the repo, so you have to write one.

## Before you begin

- Install `ffmpeg`, and the browser-test tools: run `make dsv-e2e` once. It creates `~/.cache/dsv-e2e/venv`.
- [Start `stg01`](../deploy/vm-power.md), and check that `https://stg01.dinesafeviz.com/readyz` answers `ok`.
- Make sure no deploy is running. Every merge to `main` starts one.
- Load the dashboard once with the last 15 years, so the database has the data in memory.

## Record

```mermaid
flowchart LR
    script["Playwright script<br/>drives Chromium"] --> frames["Screencast saves<br/>each frame<br/>as a PNG"]
    frames --> gif["ffmpeg joins them:<br/>10 frames a second,<br/>128 colors"]
    gif --> check["Watch it, then<br/>commit the<br/>final take"]
```

1. Write a Playwright script with one tour per GIF, at 1100 × 700. Block the Cloudflare beacon, so that the recording doesn't count as visits.
1. Save each changed frame with Chromium's screencast.
1. Join the frames with `ffmpeg`. Shorten long waits to about a second.
1. Watch the result. If a page showed an error, throw the take away and record it again.
1. Commit only the final take. Every version stays in the Git history for good.

## Script tips

| Problem | Fix |
| --- | --- |
| No mouse pointer in the frames | Headless Chromium doesn't draw one. Add a fake pointer to the page |
| Clicking a map pin does nothing | Pins are drawn on a canvas. Find the pin's color near the spot you worked out, and click its center |
| The pin is below the edge of the map | Drag the map up first, and pause before you let go |
| No "From" box in the time picker | Grafana hides it on a narrow page. Record at 1100 pixels wide |
| No 15-year option in the time picker | Type `now-15y` in "From" |
| Old numbers under "Last 15 years" | Wait for the total to change, and for the loading bars to go |
| Empty panels at the end | Grafana loads the lower panels when you scroll to them. Stop at the first two charts |
| `search.gif` is big (6.4 MB) | Use fewer frames, fewer colors or a smaller size |
