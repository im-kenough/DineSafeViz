# Testing

What DineSafeViz tests, with which tools, and where each check runs.

- To run the tests, see [Test locally before you push](../how-to/test/local-testing.md).
- For the CI jobs, see [Continuous integration](4-ci.md).
- For the security controls, see [Security controls](5-devsecops.md).

## Test levels

| Level | Tests | A test takes | Where |
| --- | --- | --- | --- |
| End to end | The whole stack, with a real browser | Seconds. The whole run takes minutes | `tests/e2e/` |
| Integration | Our code on the real Postgres and nginx images | Seconds | `tests/` |
| Unit | One piece of code, with fakes around it | Milliseconds | `tests/`, `src/dsv-app/tests/`, `src/dsv-pipeline/tests/` |

Most tests are unit tests. The higher levels are slower, so they cover only what a fake can't prove.

## Rules for every test

- **Deterministic.** The same code always gives the same result.
  - Use fixed data. On real data, check its shape, not its counts.
  - Wait for a condition, never for a fixed time.
  - Never call the internet or a shared service.
  - Fix or remove a flaky test. Don't rerun it until it passes.
- **At the cheapest level.** Use a real image only when a fake can't prove it.
- **Fast.** One database container per run, not one per test.
- **Leaves evidence.** A failure saves its logs, screenshots or report.

## When each check runs

```mermaid
flowchart LR
    commit["<b>Commit</b><br/>secret checks"] --> push["<b>Push</b><br/>lint, tests,<br/>browser tests"]
    push --> pr["<b>Pull request</b><br/>all of CI,<br/>AI reviews"]
    pr --> merge["<b>Merge</b><br/>CI again,<br/>deploy to stg"]
    merge --> piv["<b>After a deploy</b><br/>piv.sh"]
    piv --> release["<b>Release</b><br/>CI on the tag,<br/>deploy to prod, piv.sh"]
```

| Step | Where | What runs |
| --- | --- | --- |
| Commit | Your machine | gitleaks, private-key check, Terraform secret-file check |
| Push, or `make dsv-local-ci` | Your machine | CI's lint and tests. Also the browser tests, if the app changed |
| Pull request | GitHub | `ci.yml`, `code-scanning.yml` and the AI reviews. Also `dast.yml`, if the app changed |
| Merge to `main` | GitHub, then stg | `ci.yml`, `code-scanning.yml` and `dast.yml` again, then the stg deploy |
| After a deploy | Your machine | `scripts/piv.sh <env>`: read-only checks of the environment. You start it |
| Release | GitHub, then prod | `ci.yml` on the tag, then the prod deploy and `scripts/piv.sh prod01` |
| Every Monday | GitHub | Image rescan, code scanning and DAST. See [Scheduled jobs](7-schedules.md) |
| On demand | Your machine | `make dsv-check`, and `make dsv-iac-e2e` (paid) |

The first two need a one-time [setup per clone](../how-to/test/local-testing.md#set-up-your-workstation). `git push --no-verify` skips the push checks, but CI still runs them.

## Checks by type

| Type | Check | Tools | Status |
| --- | --- | --- | --- |
| Code quality | Lint | Ruff, shellcheck, yamllint, actionlint, hadolint | In CI |
| | AI code review | Claude | In CI, comments only |
| | Terraform and Ansible lint | `terraform fmt` and `validate`, tflint, ansible-lint | Local only: `make dsv-check` |
| Security | Secrets, SAST, dependencies, images, IaC, DAST | See [Security controls](5-devsecops.md) | In CI |
| Functional | Unit tests | pytest | In CI |
| | Integration tests | pytest with real Postgres and nginx images | In CI |
| | Browser tests | pytest-playwright, Chromium | In CI, when the app changed |
| | Terraform module tests | `terraform test` | Local only: `make dsv-check` |
| | Infrastructure end to end | `make dsv-iac-e2e` on stg02 | [Local, on request, paid](../how-to/test/iac-e2e.md) |
| Non-functional | Accessibility | `src/dsv-app/tests/test_a11y.py` | Partly, in CI |
| | Load | n/a | Missing |
| Operations | Smoke test | `deploy.sh` checks `/readyz` | Every deploy |
| | Post-deploy verification | `scripts/piv.sh` | [After every deploy](../how-to/test/verify-an-environment.md) |
| | Uptime monitoring | n/a | Missing |
| | Backup restore | n/a | Missing |

## Unit tests

They need no Docker and no network.

| Folder | Covers |
| --- | --- |
| `src/dsv-app/tests/` | Flask routes and templates, with a fake database |
| `src/dsv-pipeline/tests/` | CSV parsing and the pipeline steps |
| `tests/` | The shell scripts, workflow steps, systemd units, Ansible, make targets and docs links |

The script tests run against fake commands in `tests/fakes/`, such as `az`, `docker` and `gh`. A fake exits with 99 when it gets a command it doesn't know, so a typo fails the test.

## Integration tests

They run our code against the images pinned in `docker-compose.yml`, in throwaway containers.

- The `tests/` folder runs in parallel (pytest-xdist). Tests that share a container run on one worker.
- To share a new container between tests, add its fixture to `SHARED_CONTAINERS` in `tests/conftest.py`.

| File | Proves that |
| --- | --- |
| `tests/test_db_init.py` | The schema and migrations build the database and can rerun. Each role can do its job and nothing more |
| `tests/test_search_sql.py` | Search ranks results, matches every word, and pages with no gaps or repeats. The home page totals match the inspections |
| `tests/test_search_map_sql.py` | Map pins follow the list order and stop at the limit |
| `tests/test_pipeline_load.py` | The pipeline seeds, refreshes and reseeds. A failed load keeps the old data |
| `tests/test_nginx.py` | Security headers, compression, rate limits and the VM-only rules work |
| `tests/test_compose.py` | The merged VM config is hardened and publishes no ports |

## Browser tests

A real Chromium browser uses a throwaway copy of the whole stack.

| File | Use case | Covers |
| --- | --- | --- |
| `tests/e2e/test_home.py` | n/a | Dataset stats, the cards, the info page |
| `tests/e2e/test_inspections.py` | UC-USR-01 | Expand every month, change quarter, back to the same card after Back or a reload |
| `tests/e2e/test_dashboard.py` | UC-USR-02 | Grafana panels load, also over 15 years |
| `tests/e2e/test_search.py` | UC-USR-03 | Search, pages, map pins, short and empty searches |
| `tests/e2e/test_establishment.py` | UC-USR-04 | History, map, back to the same results |
| `tests/e2e/test_errors.py` | n/a | The "Page not found" page |
| `tests/e2e/test_stack.py` | n/a | Health checks and security headers |

- **Data:** on your machine, a snapshot of the dev database that never leaves it. On GitHub, a small committed sample of real rows in `tests/e2e/ci-dataset/`.
- **Fails on:** a console error, a Content Security Policy violation, an uncaught JavaScript error, or an HTTP 400 or higher from the site.
- **Ignores:** Grafana's own console errors. `test_dashboard.py` checks its panels instead.
- **Blocked:** map tiles and the Cloudflare beacon, so no test leaves the machine.

For the use cases, see [Use cases](1-use-cases.md).

## DAST (OWASP ZAP)

ZAP's baseline scan crawls the running site and reads each response for problems, such as missing headers. It's passive: it never attacks.

| | |
| --- | --- |
| Workflow | `.github/workflows/dast.yml` |
| Target | A throwaway stack with an empty database on the GitHub runner. Never a VM or the live site |
| Runs on | PRs that change `src/`, `docker-compose.yml`, `.zap/` or the workflow, every push to `main`, weekly |
| Fails on | Rules marked `FAIL` in `.zap/rules.tsv`. The rest only warn |
| Results | The job summary, and the `zap-report` artifact, kept for 14 days |

It isn't a required check, because it doesn't run on every PR.

## Known gaps

- There's no load test, uptime monitoring or alerting.
- Nothing proves that a backup can be restored.
- Terraform and Ansible checks run only on your machine.
- The `stg02` test skips the search tests. See [Run the infrastructure test](../how-to/test/iac-e2e.md#what-it-does).
