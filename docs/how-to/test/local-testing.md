# Test locally before you push

Run CI's checks and the browser tests on your workstation. Most failures show up here in minutes.

For what each test covers, see [Testing](../../ref/9-testing.md).

## Set up your workstation

You need Docker, Python 3.14 and `make`.

1. Create the virtual environment:

   ```bash
   python3.14 -m venv .venv && source .venv/bin/activate
   pip install -r requirements-ci.txt -r src/dsv-app/requirements.txt \
     -r src/dsv-app/requirements-dev.txt -r src/dsv-pipeline/requirements.txt
   ```

1. Turn on the Git hooks:

   ```bash
   pipx install pre-commit
   pre-commit install && pre-commit install --hook-type pre-push
   ```

1. Log in to [Docker Hardened Images](../../ref/20-dependencies.md#docker-hardened-images-login):

   ```bash
   docker login dhi.io
   ```

1. Copy the real data for the browser tests. This needs the dev stack: `scripts/deploy.sh dev`.

   ```bash
   make dsv-snapshot
   ```

   It saves `~/.cache/dsv-e2e/dinesafe.dump`. Never commit that file. Rerun this for newer data: the tests warn you after 30 days.

## Pick a command

```mermaid
flowchart LR
    q{"What did<br/>you change?"}
    q -- "app, scripts,<br/>Compose" --> e2e["make dsv-e2e"]
    q -- "Terraform,<br/>Ansible" --> check["make dsv-check"]
    q -- "ready to push" --> ci["make dsv-local-ci"]
```

| Command | Does | Takes |
| --- | --- | --- |
| `make dsv-e2e` | Browser tests on a throwaway stack, with your snapshot | About a minute. The first run also downloads the images |
| `make dsv-e2e-ci-dataset` | The same, with the data CI uses. No snapshot needed | About a minute |
| `make dsv-check` | Terraform, Ansible and shell checks, and `pytest tests` | Minutes |
| `make dsv-local-ci` | CI's lint and tests, then `make dsv-e2e` if the app changed | About 2 minutes |
| `scripts/local-ci.sh --no-e2e` | The same, without the browser tests | Minutes |
| `make dsv-ci-dataset` | Rebuilds the committed CI sample from the dev database | Seconds |
| `make dsv-e2e-clean` | Removes every leftover `dsv-e2e-*` stack, from any checkout | Seconds |

- `pytest tests -n auto --dist loadgroup` runs the repo tests on every core, as these commands and CI do.
  - `unrecognized arguments: -n`? Rerun the `pip install` from [step 1](#set-up-your-workstation).
- `git push` runs `make dsv-local-ci`'s script for you. In an emergency, `git push --no-verify` skips it.
- "The app changed" means `src/`, `scripts/`, `deploy/`, `docker-compose*` or `tests/e2e/`.
- To test infrastructure on real Azure, see [Run the infrastructure test on stg02](iac-e2e.md).

## Run the checks that only CI runs

`make dsv-local-ci` leaves out the secret and infrastructure scans. To run them by hand:

```bash
docker run --rm -v "$PWD:/repo" -w /repo ghcr.io/gitleaks/gitleaks:v8.30.1 git --redact .
docker run --rm -v "$PWD:/repo" -w /repo aquasec/trivy:0.76.0 \
  config --severity CRITICAL --exit-code 1 .
docker run --rm -v "$PWD:/repo" -w /repo ghcr.io/hadolint/hadolint:v2.15.1-debian \
  hadolint --failure-threshold warning src/dsv-app/Dockerfile src/dsv-pipeline/Dockerfile
```

CodeQL, the dependency review and the image scans run only on GitHub.

## What a browser test run does

1. Builds this branch's images.
1. Starts a stack called `dsv-e2e-<id>` on a free port, with its data in memory. Your dev stack and its data aren't touched.
1. Loads the data, then applies this branch's migrations to it.
1. Runs the tests in `tests/e2e/`.
1. Deletes the stack, even if a test failed.

Each checkout has its own stack, so runs can go side by side. Each uses 1 to 2 GB of memory.

## Fix a failure

Open `tests/e2e/.artifacts/<test>/`:

| File | Holds |
| --- | --- |
| `test-failed-1.png` | A screenshot |
| `console.txt` | The browser console |
| `problems.txt` | Why the page checks failed |
| `page.html` | The page as the browser had it |

| Message | Fix |
| --- | --- |
| `no snapshot at ...` | `make dsv-snapshot` |
| `the dev database isn't running` | `docker start dsv-dsv-db-1`, or `scripts/deploy.sh dev` |
| `no CI dataset at ...` | `git checkout tests/e2e/ci-dataset/` |
| `the sample is ... bytes, over the ... byte limit` | Make the sample smaller: `CI_DATASET_SQL` in `scripts/e2e.sh` |
| `a migration failed on the real data` | Fix the migration. It would fail on stg and prod too |
| `failed: <tool> ...`, with "command not found" | `source .venv/bin/activate` |
| Leftover stacks after a crash | `make dsv-e2e-clean`, when no other run is going |
