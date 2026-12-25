# About AI use and its guardrails

Where this repo uses AI (Claude), what could go wrong, and what stops it. The site itself uses no AI: visitors never reach a model.

## Where AI is used

| Use | Runs | Model | Can change |
| --- | --- | --- | --- |
| Code review | On the owner's PRs | Sonnet | Nothing. It comments |
| Security review | On the owner's PRs | Sonnet, low effort | Nothing. It comments |
| PR labels | On the owner's PRs | Haiku | Nothing. A script adds the label it picks |
| Release summary | In `rel-prod.yml` | Sonnet | Nothing. It returns text |
| [Software factory](../ref/8-software-factory.md) | On the owner's workstation | Opus and Sonnet | Code, in its own worktree |
| Claude Code sessions | On the owner's workstation | The owner picks | Code, with permission prompts |

## The idea: AI proposes, fixed checks decide

A model can be wrong, or be tricked by the text it reads. So nothing here depends on a model being right.

```mermaid
flowchart LR
    ai["AI writes code<br/>or comments"] --> checks{"Required checks:<br/>tests, scans,<br/>CodeQL"}
    checks -- fail --> ai
    checks -- pass --> risky{"Changes<br/>production?"}
    risky -- yes --> owner["Owner<br/>reviews"]
    risky -- no --> merge["Merge"]
    owner --> merge
```

- The AI reviews are a second pair of eyes. They can't approve or block a merge.
- The required checks are ordinary tools, listed in [Continuous integration](../ref/4-ci.md).
- A prod deploy always needs the owner's approval.

## What could go wrong

| Risk | What it means here | Main guardrail |
| --- | --- | --- |
| Hallucination | A made-up bug, label or "tests pass" | Reviews must check findings with real tools. The factory runs the tests itself |
| Prompt injection | Text in a PR or issue gives the model orders | Only text from the owner and Claude's bot reaches the model |
| Too much power | A mistake or a trick does real damage | Read-only access and short lists of allowed commands |
| Leaked secrets | The model repeats something private in public | No internet access in GitHub Actions. Secrets are scanned for and kept out of the repo |
| Cost abuse | Strangers trigger paid runs | Only the owner's own PRs start a run |
| Unreviewed changes | AI code reaches production unchecked | Required checks, and a human for risky paths |

## In GitHub Actions

All four workflows share the same limits:

- **Who can start one:** only the owner. Forks, other people and bots can't.
- **What it can do:** no edits, no web, and only the commands it needs. The GitHub token is read-only, except in the job that adds the label.
- **What it can cost:** each job has a time limit, and a new push cancels the old review.
- **What it runs on:** actions are pinned to a commit. `tests/test_workflows.py` checks that.

Each one also has its own:

- **Code review** proves its findings with linters and tests. That runs the PR's code, which is safe only because the PR is the owner's.
- **Security review** never runs the PR's code.
- **Labels** have to be ones that exist, or the job fails.
- **Release summary** gets two commit IDs, not free text. If it fails, the release goes out with the normal notes.

## In the software factory

The factory can merge code without a person, so it has the most guardrails:

- **A script decides each step.** `factory.py` reads fixed verdicts from files. The model never picks what happens next.
- **Claims are checked.** The script runs CI's lint and tests, looks for secrets, and checks that the branch is clean.
- **Reviewers start fresh.** Four separate agents review the work, and the visual ones must open the page.
- **Risky paths need a person.** Changes to infrastructure, workflows, scripts, the database or dependencies [always stop](../ref/8-software-factory.md#gated-paths).
- **It gives up.** After two rounds, it stops and asks.

## In Claude Code sessions

The project rules tell Claude to:

- never commit secrets
- never change stg or prod in Azure. It writes a script, and the owner runs it
- test only on `localhost`, never on the live site
- show a plan before it opens public issues

These are instructions, not locks. The locks are the permission prompts, the branch rules and the required checks.

## Known gaps

- **The factory's agents have broad local permissions**, such as `curl` and `docker`. A sandbox would be safer.
- **App and docs changes can merge with no human review.** That's a choice for a one-person project.
- **Reviews miss things.** The low-effort security review is a trial.
- **The release summary is published without a preview.** To see it first, run `rel-notes-summary.yml` by hand. It also reads commit messages, which can include text from Dependabot.
