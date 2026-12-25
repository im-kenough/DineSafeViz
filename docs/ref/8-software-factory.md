# Software factory

The parts of the `/factory` command: its loop, commands, files and limits. To use it, see [Use the software factory](../how-to/software-factory/use-the-software-factory.md).

It turns a GitHub issue into a merged PR. It runs in Claude Code on the owner's workstation. Its code is in `.claude/skills/factory/`, which is kept in a private repo.

```mermaid
flowchart TB
    issue(["Issue"]) --> spec["Write a spec"]
    spec --> build["Build and test"]
    build --> review{"4 reviews: security,<br/>UX, UI, code"}
    review -- "changes, max 2 rounds" --> build
    review -- pass --> gated{"Gated paths?"}
    gated -- no --> approver["Approver"]
    gated -- yes --> human(["needs-human:<br/>you decide"])
    approver -- unsure --> human
    approver -- yes --> ci["PR and CI"]
    human -- approve --> ci
    ci --> merge(["Merge"])
```

## Commands

`<id>` is the issue number.

| Command | Does |
| --- | --- |
| `/factory <id> [<id> ...]` | Builds these issues, in this order |
| `/factory next [N]` | Builds the next N issues in the backlog |
| `/factory update` | Adds new issues to the backlog |
| `/factory resume` | Shows every job, and continues after a restart |
| `/factory approve <id>` | Merges a job that stopped at `needs-human` |
| `/factory rework <id> <note>` | Sends a job back to the builder |
| `/factory retry <id>` | Continues a job after you fix what stopped it |
| `/factory clean` | Removes merged jobs from the dashboard |

## Which issues it takes

| Issue | Taken |
| --- | --- |
| Open, with the `factory` label | Yes, lowest number first |
| Blocked by an open issue | Later, when that one closes |
| `[manual]` or `(tracking)` in the title | Never |

## Gated paths

A job that changes one of these always stops at `needs-human`:

`.github/`, `infra/`, `deploy/`, `scripts/`, `src/dsv-db/`, Dockerfiles, `docker-compose*.yml` and `requirements*.txt`

## Limits

| Limit | Value |
| --- | --- |
| Jobs at once | 3 |
| Review rounds | 2 |
| Tries per step | 2 |
| Rounds of PR comments | 2 |

After that, the job stops at `needs-human`.

## Files

They're all in `factory/`, which Git ignores.

| File | Holds |
| --- | --- |
| `backlog.md` | Issues to build, in order |
| `board.json` | The state of each job |
| `jobs/<job-id>/` | The spec, build notes, reviews and decision of one job |
| `jobs/<job-id>/cost.md` | What the job cost, per run and per agent |
| `merged.md` | Finished jobs, with their PR and cost |
| `dashboard.html` | A read-only page that shows the board |

## Cost

The cost shown for a job is an estimate: what the same work would cost at Claude API prices. On a Claude plan, you pay the plan instead. It leaves out the main session, which all jobs share.
