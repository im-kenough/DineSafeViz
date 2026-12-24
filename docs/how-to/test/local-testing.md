# Test locally before you push

Run the app on real data in a real browser, and run CI's checks, on your
workstation. Most failures show up here in minutes, not later in a PR.

## Once per workstation

- Log in to Docker Hardened Images: `docker login dhi.io` ([why](../../ref/20-dependencies.md#docker-hardened-images-login))
- Tools: Docker, `python3`, and the repo venv (`source .venv/bin/activate`, from `pip install -r requirements-ci.txt`).
- Turn on the pre-push hook: `pre-commit install --hook-type pre-push`
- Copy the real data (needs the dev DB running: `scripts/deploy.sh dev`, or `docker start dsv-dsv-db-1`):
  - `make dsv-snapshot`
  - Saves `~/.cache/dsv-e2e/dinesafe.dump`, outside the repo.
    - It's real data: it stays on the workstation. Never commit it.
  - Rerun it for fresher data. Runs warn when it's over 30 days old.
- The CI dataset (`tests/e2e/ci-dataset/inspections.csv.gz`) is committed: nothing to set up.
  - A small sample of real inspections, for runs with no snapshot (CI). See its `README.md`.
  - Refresh it: dev DB running, then `make dsv-ci-dataset`.

## Commands

| Command | Does | Time |
|---|---|---|
| `make dsv-check` | Every check that needs no Azure | Minutes |
| `make dsv-e2e` | Browser tests on a throwaway stack | ~3–5 min |
| `make dsv-e2e-ci-dataset` | Same, loaded with the committed CI dataset, not the snapshot (`scripts/e2e.sh run --ci-dataset`) | ~3–5 min |
| `make dsv-ci-dataset` | Rewrites the CI dataset from the dev DB (`scripts/e2e.sh ci-dataset`) | Seconds |
| `make dsv-local-ci` | CI's Lint and Test checks, then `dsv-e2e` if `src/`, `scripts/`, `deploy/`, `docker-compose*` or `tests/e2e/` changed. Skips everything if only `README.md`, `.zap/rules.tsv` or `.gitleaksignore` changed | ~5–10 min (seconds when it skips; a new clone first builds the browser-test venv) |
| `scripts/local-ci.sh --no-e2e` | Same, never the browser tests | Minutes |
| `make dsv-e2e-clean` | Removes every leftover `dsv-e2e-*` stack (never dev) | Seconds |
| `make dsv-iac-e2e` | Builds, checks and destroys stg02 in Azure. Paid: about $0.25 CAD a run | Longer |
| `git push` | Runs `scripts/local-ci.sh` first (pre-push hook) | Same |
| `git push --no-verify` | Skips the hook. Emergencies only; CI still runs | — |

## Local vs GitHub

| Check | Local | GitHub (on a PR) |
|---|---|---|
| `Lint` | `make dsv-local-ci`: Ruff, shellcheck, yamllint, actionlint, zizmor | Yes |
| `Secret scan`, `IaC scan` | No: run gitleaks, Trivy and hadolint by hand (`docs/ref/4-ci.md`) | Yes |
| `Test (<suite>)` | `make dsv-local-ci`: the three pytest suites | Yes, one leg per suite |
| `Dependency review` | No | Yes |
| `Build and scan` | No (`make dsv-e2e` builds the images, doesn't scan them) | Yes |
| `CodeQL` | No | Yes |
| Browser tests (`tests/e2e/`) | `make dsv-e2e` (snapshot) or `make dsv-e2e-ci-dataset` (CI dataset) | Yes, required; runs on app changes only, on the CI dataset |
| `dsv-iac-e2e` | Local only, paid (CAD) | No |

## What `make dsv-e2e` does

1. Builds this branch's images.
2. Starts a throwaway stack for this checkout, `dsv-e2e-<id>`, on a free port Docker picks. It prints the URL.
   - Dev (`dsv`, `localhost:8080`) and its data are never touched.
   - Each checkout (e.g. each factory worktree) gets its own stack, so runs can go side by side.
   - The factory runs at most 3 jobs at once, so expect up to 3 stacks side by side.
   - Each run uses about 1–2 GB of RAM (3 runs: ~3–6 GB). Check `free -g` first.
3. Loads the snapshot (`make dsv-e2e-ci-dataset`: the CI dataset), then applies this branch's migrations to it.
   - A migration that breaks on real data fails here.
4. Runs the browser tests in `tests/e2e/` (pytest + Playwright, Chromium).
5. Deletes the stack and its data, pass or fail (Ctrl-C too).

## What the browser tests check

- User flows, one file per use case (`docs/ref/1-use-cases.md`):
  - `test_search.py`: search, pager, map pin, no results
  - `test_establishment.py`: history newest first, map
  - `test_inspections.py`: expand all, previous and next quarter
  - `test_dashboard.py`: Grafana panels load in the frame
- On every page:
  - No console errors, including CSP violations
  - No page asset (CSS, JS, images) failing with 4xx/5xx
- `test_stack.py`: `/healthz`, `/readyz`, nginx security headers
- Real data, so they check shape ("at least one result"), not counts.
- Map tiles are a blank stand-in. The tests don't call OpenStreetMap.

## When something fails

- `make dsv-e2e` names the failed tests.
- Open `tests/e2e/.artifacts/<test>/` (gitignored):
  - `test-failed-1.png`: screenshot
  - `console.txt`: the browser console
  - `problems.txt`: why the page checks failed
  - `page.html`: the page as the browser had it
- `make dsv-local-ci` prints `failed: <command>` for the check that failed.

| Message | Fix |
|---|---|
| `no snapshot at ...` | `make dsv-snapshot` |
| `no CI dataset at ...` | `make dsv-ci-dataset` (or restore it: `git checkout tests/e2e/ci-dataset/`) |
| `the sample is ... bytes, over the ... byte limit` | Make the sample smaller in `scripts/e2e.sh` (`CI_DATASET_SQL`) |
| `the dev database isn't running` | `docker start dsv-dsv-db-1` |
| Leftover stacks after a crash (`docker compose ls`) | `make dsv-e2e-clean` |
| `failed: <tool> ...` with "command not found" | `source .venv/bin/activate` |
| `a migration failed on the real data` | Fix the migration; it would fail on stg/prod too |

## Not covered

- Cloudflare, Azure (except `make dsv-iac-e2e`), the live site. Tests use `localhost:8080` or throwaway stacks only. Never test against `https://dinesafeviz.com`.
- `make dsv-iac-e2e` on stg02: see [Run the IaC end-to-end test on stg02](iac-e2e.md).
