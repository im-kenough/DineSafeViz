# Testing

What DineSafeViz tests, which tools it uses, where each check runs, and the
rules every test must follow. For
how the CI workflows run, see [Continuous integration](4-ci.md). For the
security controls by stage, see [DevSecOps](5-devsecops.md).

## Overview

- **Test pyramid:** many fast, cheap tests at the bottom, a few slow ones at the top.
  - **Unit:** one piece of code on its own, with fakes for everything around it. Milliseconds.
  - **Integration:** our code against a real dependency (the Postgres or nginx image). Seconds.
  - **End-to-end (e2e):** a real browser uses the whole stack, like a visitor. Minutes.
- **Beside the pyramid:** lint, security scans, smoke tests, and monitoring.
- Every PR runs the checks automatically. The required ones block the merge.

## Design requirements

Every test and check must be all three of these. A test that isn't doesn't merge.

- **Deterministic:** the same code always gives the same result.
  - Fixed or frozen test data. Real data is checked for shape, not counts.
  - No fixed sleeps. Wait for a condition (`expect()`, health checks), with a timeout.
  - No real internet or shared services. Fake or block them (`tests/fakes/`, blocked map tiles).
  - Each run gets its own throwaway containers and cleans them up.
  - A flaky test is a bug: fix it or remove it. Never rerun until it's green.
- **Efficient:** each check sits at the cheapest level that can catch the problem.
  - Prefer a unit test; use a real image only when the fake can't prove it.
  - Cheap checks first, slow ones later (lint, then tests, then build and scan).
  - Run only what a change needs (the browser tests and DAST run only for app changes).
- **Performant:** fast feedback keeps people running the tests.
  - Unit suites finish in seconds; one shared database container per run, not one per test.
  - Containers start with `--wait` on health checks, never a fixed delay.
  - A test that gets slow is a bug, like a flaky one.
- **Leaves evidence:** a failure saves its logs, screenshots or report, so nobody has to rerun it to see why.

## Checks at a glance

✅ in place · ⚠️ partly · ❌ missing

| Category | Check | Status | Tools | Where it runs |
|---|---|---|---|---|
| **Code quality** | Lint | ✅ | Ruff, shellcheck, yamllint, actionlint, hadolint | `ci.yml` Lint and IaC scan, every PR |
| | AI code review | ✅ | Claude | `claude-code-review.yml` |
| | Terraform format and lint | ⚠️ local only | `terraform fmt`, tflint | `infra/make/dsv.mk` |
| **Security** | Secret scan | ✅ | gitleaks (full history), GitHub push protection | pre-commit hook, `ci.yml` Secret scan |
| | Workflow security | ✅ | zizmor | `ci.yml` Lint, every PR |
| | SAST (reads the code for security bugs) | ✅ | CodeQL, Ruff Bandit rules | `code-scanning.yml`, `ci.yml` |
| | Dependency scan | ✅ | Dependency review, Trivy, Dependabot | `ci.yml`, `code-scanning.yml` |
| | Image scan | ✅ | Trivy, Grype (`dhi.io` images) | `ci.yml` Build and scan, `rescan-images.yml` weekly |
| | IaC misconfiguration scan | ✅ | Trivy config | `ci.yml` IaC scan (full table, CRITICAL gate), `code-scanning.yml` (push, weekly) |
| | DAST (checks the running site from outside) | ✅ report + header gate | OWASP ZAP baseline scan | `dast.yml`, app PRs, `main`, weekly |
| | AI security review | ✅ | Claude | `claude-security-review.yml` |
| **Functional tests** | Unit tests | ✅ | pytest | `ci.yml` Test (<suite>), every PR |
| | Integration tests | ✅ | pytest + real Postgres and nginx images | `ci.yml` Test (repo), every PR |
| | End-to-end browser tests | ✅ | pytest-playwright, Chromium | `ci.yml` Browser tests (app changes), `make dsv-e2e`, `make dsv-local-ci` |
| | IaC tests | ⚠️ opt-in, paid | Terraform + Ansible on stg02, then the browser tests | `make dsv-iac-e2e` ([IaC e2e](../how-to/test/iac-e2e.md)) |
| **Non-functional tests** | Accessibility | ⚠️ | unit checks in `test_a11y.py`, factory `ux-reviewer` | `ci.yml` Test (dsv-app) |
| | Load test | ❌ | (free: k6 or Locust, against local or stg only) | n/a |
| **Operations** | Smoke test after deploy | ✅ | `deploy.sh` checks `/readyz` through nginx | every deploy, stg and prod |
| | Post-implementation verification (PIV) | ✅ | `scripts/piv.sh`: Azure, containers, data, isolation, site, browser tests | your machine, run by you after a deploy ([Verify an environment](../how-to/test/verify-an-environment.md)) |
| | Uptime monitoring and alerts | ❌ | (free: UptimeRobot free tier or Grafana alerts) | n/a |
| | Backup restore test | ❌ | pre-deploy snapshots only ([UC-SYS-04](1-use-cases.md)) | n/a |

## When each check runs

In order, from your keyboard to production.

| # | Step | Trigger | Where | What runs | Lives in |
|---|---|---|---|---|---|
| 1 | Commit | `git commit` | your machine | gitleaks, private-key check, Terraform secret-file block | `.pre-commit-config.yaml` |
| 2 | Push | `git push` or `make dsv-local-ci` | your machine | CI's lint and tests (skipped if only `docs/`, `README.md`, `.zap/` or `.gitleaksignore` changed); the **browser tests** if `src/`, `scripts/`, `deploy/`, `docker-compose*` or `tests/e2e/` changed | `scripts/local-ci.sh`, `scripts/e2e.sh` |
| 3 | Pull request | open or update a PR | GitHub | Lint, Secret scan, IaC scan (full Trivy IaC table, CRITICAL gate), Test (<suite>), Dependency review, Build and scan (all **required**) | `ci.yml` |
| | | | | Browser tests on the CI dataset (required; runs on app changes only) | `ci.yml`, `scripts/e2e.sh` |
| | | | | CodeQL, Trivy dependencies | `code-scanning.yml` |
| | | | | ZAP baseline (app changes only, not required) | `dast.yml` |
| | | | | AI code and security reviews (report only) | `claude-*-review.yml` |
| 4 | Merge | push to `main` | GitHub, then stg VM | `ci.yml` again (browser tests if the app changed), publish images, deploy to stg; `deploy.sh` checks `/readyz` | `ci.yml`, `scripts/deploy.sh` |
| | | | | code scanning and ZAP again | `code-scanning.yml`, `dast.yml` |
| | | you run `scripts/piv.sh <env>` after the stg deploy | your machine | PIV: read-only checks of the VM and the site | `scripts/piv.sh` |
| 5 | Weekly | Monday 06:17, 06:29, 06:41 UTC | GitHub | image rescan, code scanning, ZAP | `rescan-images.yml`, `code-scanning.yml`, `dast.yml` ([Schedules](7-schedules.md)) |
| 6 | Release | you run `rel-promote.yml`, approve `rel-deploy.yml`, run `scripts/piv.sh prod01`, then `rel-prod.yml` once it passes | GitHub, then prod VM, then your machine (PIV) | `ci.yml` on the `v*` tag gates the publish; `deploy.sh` on prod checks `/readyz`; PIV checks prod before you publish | `rel-*.yml`, `scripts/deploy.sh`, `scripts/piv.sh` |
| 7 | On demand | `make dsv-check` | your machine | Terraform fmt, validate, test; tflint; ansible-lint | `infra/make/dsv.mk` |
| | | `scripts/piv.sh dev\|stg01\|stg02\|prod01` | your machine | PIV: read-only checks of one environment | `scripts/piv.sh` |
| | | `make dsv-iac-e2e` | your machine + Azure (paid) | build stg02, deploy, browser tests, destroy | `infra/scripts/iac-e2e.sh` |

- Steps 1 and 2 need a one-time install per clone: `pre-commit install` and `pre-commit install --hook-type pre-push`.
- `git push --no-verify` skips step 2, but step 3 runs the browser tests again on GitHub, so a broken flow still shows up on the PR.
  - The job checks paths itself: doc-only and `.github/`-only changes show it as skipped (passed), never pending.

## Unit tests

- Fast, no Docker, no network. Fakes stand in for the database, Azure, and the CLIs.
- Where they live:
  - `src/dsv-app/tests/`: Flask routes and templates, with a fake DB connection (`db_fakes`)
  - `src/dsv-pipeline/tests/`: CSV parsing and the pipeline steps, with fakes
  - `tests/`: the ops scripts (`deploy.sh`, `pipeline.sh`, `infra/scripts/*`), run against the fake commands in `tests/fakes/`
    - Tools: `az`, `curl`, `docker`, `gh`, `git`, `make`, `ssh`, `systemctl`, `terraform`
    - Small ones: `df`, `id`, `sleep`
    - A fake tool fails with exit 99 on a command it doesn't know, so a new or mistyped command shows up as a failed test (`ssh` runs what it gets, with the other fakes)
  - `tests/`: static config checks: systemd units, Ansible, workflows, make targets
  - `tests/`: the release, deploy and VM power workflows' shell steps, run in bash with the same fakes
- Run: `.venv/bin/python -m pytest tests` (and the two `src/*/tests` folders).

## Integration tests

Our code against the real images pinned in `docker-compose.yml`. They live in
`tests/` and run in `ci.yml`'s Test (repo) leg and locally. Each test run starts its
own throwaway containers and removes them at the end.

| File | Real dependency | What it proves |
|---|---|---|
| `tests/test_db_init.py` | Postgres | `init.sql`, `set-passwords.sh` and the migrations build the database |
| | | each role (app, migrator, Grafana) can do its job and nothing more |
| | | migrations rerun cleanly, roll back whole on failure, and can run at the same time |
| | | the search indexes exist and the app's lookups use them |
| `tests/test_search_sql.py` | Postgres, migrated | the search SQL ranks results right, matches every word, and pages with no gaps or repeats |
| `tests/test_search_map_sql.py` | Postgres, migrated | the map pins follow the list order, use the newest located row, and stop at the limit |
| `tests/test_pipeline_load.py` | Postgres | `pipeline.load()` seeds, refreshes and reseeds the data |
| | | a failed load keeps the old data, and two loads wait for each other |
| `tests/test_nginx.py` | nginx | `nginx.conf` and the VM snippet are valid |
| | | security headers and the strict CSP are on every app page |
| | | search, Grafana query and short-link rate limits work, per visitor |
| | | the VM hides the Grafana login and lets visitors only read Grafana |
| `tests/test_compose.py` | Docker Compose CLI | the merged Compose config: VM hardening, no published ports, secrets from `.env` |

## End-to-end tests

A real Chromium browser uses a whole throwaway stack built from this checkout,
loaded with frozen real data.

- **How-to:** [Test locally before you push](../how-to/test/local-testing.md)
- **Where, and on which data:**
  - Your workstation, `make dsv-e2e`: a snapshot of the dev database, which never leaves it
  - GitHub, `ci.yml` Browser tests (app changes only): the committed CI dataset, a small sample of real rows in `tests/e2e/ci-dataset/`
  - Your workstation, `make dsv-e2e-ci-dataset`: the same data as GitHub
  - Against a deployed site, no throwaway stack: `scripts/piv.sh` and `make dsv-iac-e2e`
- **Deterministic by design:**
  - each checkout gets its own stack, `dsv-e2e-<id>`, on a port Docker picks
  - map tiles and the Cloudflare beacon are blocked, so no real internet
  - real data, so tests check shape, not counts
  - `expect()` waits and retries instead of fixed sleeps
- **Fails on:**
  - a console error, CSP violations included
  - a page error (an uncaught JavaScript exception)
  - an HTTP 400+ response from this site
- **Doesn't fail on:**
  - Grafana's own console errors and responses (`/analytics/`). `test_dashboard.py` checks that its panels load, and that no query fails on the 15-year range.
  - load errors of the blocked Cloudflare beacon. A CSP block of it still fails.
- **Evidence:** screenshot, console log and HTML in `tests/e2e/.artifacts/<test>/`.

| File | Use case | What a visitor can do |
|---|---|---|
| `tests/e2e/test_home.py` | n/a | the home page shows the dataset stats |
| | | the Dashboard and Inspections cards open their pages |
| | | the top bar's Info link opens the info page, with its stats |
| `tests/e2e/test_inspections.py` | UC-USR-01 | expand every month on the inspections page; step back a quarter and forward again |
| | | pick a quarter from the top bar's Inspections menu |
| `tests/e2e/test_dashboard.py` | UC-USR-02 | open the dashboard and see the Grafana panels load |
| | | pick a 15-year range and see data in the top four panels |
| `tests/e2e/test_search.py` | UC-USR-03 | search from the home page and see result cards, status badges and map pins |
| | | search from the top bar on another page |
| | | a one-letter search shows a hint, not an error |
| | | page to 2 and back; click a map pin to open its card |
| | | a nonsense search says "no results" |
| `tests/e2e/test_establishment.py` | UC-USR-04 | open a restaurant and see its history, newest first, with a map |
| | | click the map pin to open the restaurant's card |
| | | the pin popup clears the zoom buttons on a narrow screen |
| | | "back to results" returns to the same search |
| `tests/e2e/test_errors.py` | n/a | a made-up link shows the "Page not found" page, and its button goes home |
| `tests/e2e/test_stack.py` | n/a | the health checks pass and the security headers arrive through nginx |

Use cases: [docs/ref/1-use-cases.md](1-use-cases.md).

## DAST (OWASP ZAP)

- **What:** ZAP's baseline scan crawls the running site and reads every response for security problems: missing headers, leaked errors, unsafe cookies.
  - Passive only. It never sends attacks, so it's safe to run often.
- **Where:** `.github/workflows/dast.yml` starts the whole stack on the GitHub runner (empty database, migrations applied) and scans `http://localhost:8080`.
  - Never `dinesafeviz.com` or a VM.
- **When:** PRs that touch `src/`, `docker-compose.yml` or `.zap/`; every push to `main`; Mondays 06:41 UTC; manual.
- **Gate:** rule levels live in `.zap/rules.tsv`.
  - `FAIL`: fails the job. Only rules the stack already passes, so they catch regressions.
  - `WARN` (the default): reported only.
- **Read the results:** the job summary, or the `zap-report` artifact (HTML, kept 14 days).
- **To tighten it:** once a WARN is fixed, set its rule to `FAIL` in `.zap/rules.tsv`.
- **Not a required check yet.** Add `ZAP baseline scan` to the `force-pr-force-checks` ruleset once it has run green for a while.
  - It runs only on app PRs, so a required check would block the rest. Drop the `paths:` filter first if it becomes required.

## Known gaps

- No load test, uptime monitoring or alerting.
- Backups are pre-deploy snapshots; no test proves a restore works.
- `terraform fmt` and tflint run only locally.
