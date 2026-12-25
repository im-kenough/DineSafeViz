# Use the software factory

Turn GitHub issues into merged PRs with `/factory` in Claude Code. You write the issues and step in when it asks. For how it works, see [Software factory](../../ref/8-software-factory.md).

## Set up your workstation

1. [Set up local testing](../test/local-testing.md#set-up-your-workstation), including the snapshot. The factory doesn't start without it.
1. Sign in to GitHub: `gh auth login`.
1. Install the reviewers' browser tools:

   ```bash
   .claude/skills/factory/preview.sh setup
   ```

## Build an issue

1. Open an issue with the `factory` label. Put everything the builder needs in its body.
   - One issue is one PR.
   - If it has to wait for another issue, mark it as blocked by that one.
1. In Claude Code, add it to the backlog:

   ```text
   /factory update
   ```

1. Start it. Use `next 3` for up to three at once, or name the issues: `/factory 463 470`.

   ```text
   /factory next
   ```

The factory then writes a spec, builds it, reviews it, opens a PR and merges it. When it's done, it prints the PR and the cost.

## Watch the jobs

Type `/factory resume`, or open the dashboard:

```bash
cd factory && python3 -m http.server 8765 -b 127.0.0.1
```

Then go to `http://127.0.0.1:8765/dashboard.html`. Keep `-b 127.0.0.1`, so that only your machine can reach it.

## Handle a job at needs-human

A job stops there when it changes a [gated path](../../ref/8-software-factory.md#gated-paths), or when the approver is unsure or a step keeps failing. It's then assigned to you on GitHub.

1. Read the PR, and `decision.md` and the reviews in `factory/jobs/<job-id>/`.
1. Decide:

   | If | Run |
   | --- | --- |
   | The work is good | `/factory approve <id>` |
   | It needs changes | `/factory rework <id> <what to change>` |
   | Something else stopped it, like Docker being off | Fix that, then `/factory retry <id>` |

You can't rework a merged job. Open a new issue instead.

## Clean up

| To remove | Run |
| --- | --- |
| Merged jobs | `/factory clean` |
| The dev stack | `docker compose down` |
| Leftover test stacks, when no job is running | `make dsv-e2e-clean` |
