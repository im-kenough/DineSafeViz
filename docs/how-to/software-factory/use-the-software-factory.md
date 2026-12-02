# Use the software factory

Turn GitHub issues into merged PRs. The factory specs, builds, reviews and merges each issue. You open the issues and step in when it asks.

## Once per workstation

- Tools: Docker, `gh auth login`, the repo venv.
- Reviewer browser tools: `.claude/skills/factory/preview.sh setup`
- Real data for the browser tests (needs the dev DB: `scripts/deploy.sh dev`):
  - `make dsv-snapshot`
  - Saves `~/.cache/dsv-e2e/dinesafe.dump`. The factory won't start jobs without it.

## The workflow

- **1. You: write the issue**
  - Open a GitHub issue with the `factory` label.
  - Put everything the builder needs in the body. See `.claude/rules/github-issues.md`.
  - Chunks that must go in order: mark "blocked by". The factory honours it.
  - Titles with `[manual]` or `(tracking)` are skipped. A human does those.
- **2. You: refresh the backlog**
  - `python3 .claude/skills/factory/update_backlog.py`
  - Details: [ref/8-software-factory.md](../../ref/8-software-factory.md#refresh-the-backlog)
- **3. You: start jobs**
  - In Claude Code: `/factory next` (one job) or `/factory next 3` (up to 3).
  - 3 jobs run at once at most. The rest wait.
  - Or pick issues: `/factory 463 470 471`. They start in that order as slots free up. "Blocked by" still applies.
  - Every job needs an issue. The job is named after it, like `463-give-grafana-own`.
- **4. You: watch (optional)**
  - Start the dashboard: [ref/8-software-factory.md](../../ref/8-software-factory.md#dashboard)
  - Or ask: `/factory resume`
  - Both show each job's API cost so far.
- **5. Factory: does the work (no action)**
  - Spec, build, four reviews (security, UX, UI, code), then the approver.
  - A review that asks for changes sends the job back to the builder. Max 2 rounds.
- **6. Factory: opens the PR and merges (no action)**
  - Waits for CI and for review threads to be resolved.
  - Fixes new PR comments from the Claude review bot and you. Comments from anyone else go to `needs-human`.
  - Squash merges into `main`.
- **7. You: handle `needs-human`**
  - See the table below.

## When a job stops at `needs-human`

- The dashboard and `/factory resume` show the job id and the reason.
- Common reasons: it touched gated paths (`.github/`, `infra/`, `deploy/`, `scripts/`, `src/dsv-db/`, Dockerfiles, `docker-compose*.yml`, `requirements*.txt`), the approver was unsure, or reviews still failed after 2 rounds.

| What you decide | Run |
|---|---|
| The work is fine, merge it | `/factory approve <job-id>` |
| It needs changes | `/factory rework <job-id> <what to change>` |
| A fixable problem stopped it (for example the dev stack was down) | Fix it, then `/factory retry <job-id>`. The job picks up where it stopped |

- `<job-id>` is the issue number, like `/factory approve 463`.
- Before approving, read the PR and the job's files in `factory/jobs/<job-id>/` (`decision.md`, `review-*.md`).
- Gated paths need your eyes. Review those PRs yourself.

## After it merges

- The issue closes through `Closes #N` in the PR.
- API cost: the done line shows the job's total, like `(API cost $6.50)`.
  - Breakdown per run and per agent: `factory/jobs/<job-id>/cost.md`
  - It's an estimate at Claude API prices. Details: [ref/8-software-factory.md](../../ref/8-software-factory.md#job-api-cost)
- Pull `main` to get the change.
- A merged job can't be reworked. Open a new issue instead.

## Clean up

- Merged jobs: `/factory clean`
  - Removes their folders in `factory/jobs/` and their cards on the dashboard.
  - Each one leaves a line in `factory/merged.md` with its PR and API cost.
- Dev stack left running: `docker compose down` from the repo root.
- Leftover test stacks: `make dsv-e2e-clean`. Only when no job is running, since it removes every `dsv-e2e-*` stack.
