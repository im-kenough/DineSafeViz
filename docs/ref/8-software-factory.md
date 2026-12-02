# Software factory

Local tools for the software factory (`/factory`). To use the factory, see
[how-to/software-factory/use-the-software-factory.md](../how-to/software-factory/use-the-software-factory.md).

## Refresh the backlog

Adds new open GitHub issues to `factory/backlog.md`.

```
python3 .claude/skills/factory/update_backlog.py
```

- Run it from the repo root. Needs `gh auth login` done once.
- Which issues it adds:
  - Open issues with the `factory` label.
  - Lowest number first, at the end of the file.
- What it leaves alone:
  - Issues already on a backlog line (ticked or not). Running it twice adds nothing twice.
  - Titles with `[manual]` or `(tracking)`. It prints them so you see what a human must do.
- It never moves or edits lines already in the file.
- `/factory` never runs it for you. Run it after you open or change issues.
- Then `/factory next` picks the first unticked line.

## Dashboard

A read-only web page that shows each factory job moving through the loop.
It reads `factory/board.json` and `factory/backlog.md`, and refreshes itself.

### Start it

```
cd factory && python3 -m http.server 8765 -b 127.0.0.1
```

- Open http://127.0.0.1:8765/dashboard.html
- Stop it with Ctrl+C.

### Notes

- **Why a server:** browsers block a page opened from disk (`file://`) from reading `board.json`.
- **Local only:** `-b 127.0.0.1` keeps it off the network. Don't change it.
- **Empty board:** `board.json` is gitignored and written only by `/factory`. No jobs run yet means nothing to show.
- **Port in use:** pick another port and use it in the URL.

## Job API cost

What each factory job's agents would cost at Claude API prices.

- Where it shows:
  - The done line: `== done merged <PR link> (API cost $6.50)`
  - `/factory resume` and the dashboard: each job's API cost so far
  - `factory/jobs/<job-id>/cost.md`: the breakdown, per run and per agent (model, tokens, cost)
- How it's worked out:
  - Claude Code keeps a transcript for each agent, with every reply's model and token counts.
  - Every agent prompt starts with `job: <job-id>`, so the factory finds all of a job's agents, in every session.
  - Runs add up. A job that spent $1.50, stopped, then spent $5.00 to finish shows $6.50. `cost.md` lists each session as its own run.
- It's an estimate:
  - On a Claude plan you pay the plan. This shows what the same work would cost on the API.
  - Not counted: the main session that runs `/factory`. All jobs share it.
  - Prices live in `PRICES` in `.claude/skills/factory/factory.py`. Update them when model prices change.
