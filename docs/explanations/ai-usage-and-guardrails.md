# AI usage and guardrails

Where AI (Claude) is used in this repo, and what stops it from being wrong,
tricked, or harmful.

- Scope: `.github/workflows/`, the software factory (`.claude/`), and
  day-to-day Claude Code sessions.
- The running app (`src/`) uses **no AI**. No LLM calls, no AI SDKs, no AI
  in the data pipeline. Visitors to the site never touch a model.

## 1. Threat categories

The guardrails below are mapped to these risks:

- **Hallucination:** the model states or does something false (a made-up bug,
  a made-up label, a wrong summary).
- **Prompt injection:** text the model reads (PR diff, issue, commit message,
  comment) carries instructions that hijack it.
- **Excess agency:** the model has more tools or permissions than the task
  needs, so a mistake or hijack can do real damage.
- **Secret / data leak:** the model repeats secrets or private data in public
  output.
- **Cost abuse:** strangers trigger paid model runs on a public repo.
- **Unreviewed change:** AI output reaches `main` or prod without a check.

## 2. Shared guardrails (all GitHub Actions uses)

Every Claude workflow uses `anthropics/claude-code-action` with the same base:

- **Pinned action:** pinned to a full commit SHA with a `# vX.Y.Z` comment.
  - `tests/test_workflows.py` enforces SHA pins on every workflow.
- **Least privilege:**
  - Top-level `permissions: contents: read`.
  - Jobs add only what they need. Only the labeler gets `pull-requests: write`.
  - `id-token: write` is only for the OIDC sign-in to the Claude GitHub App.
  - `actions/checkout` sets `persist-credentials: false`, so the model can't
    reuse the git token.
- **Tool allow-lists:** `--allowedTools` lists the exact commands allowed
  (e.g. `Bash(gh pr diff:*)`).
  - `--disallowedTools "Edit,Write,NotebookEdit,WebFetch,WebSearch"` on all of
    them: no file edits, no internet.
  - No internet = no way to exfiltrate data to an outside URL, and no way to
    fetch more instructions.
- **Who can trigger it (PR workflows):** the job only runs when all are true:
  - the PR comes from this repo (not a fork)
  - the PR author is the repo owner
  - the actor (who pushed) is the repo owner
  - Strangers can still comment on the owner's PR. So a workflow step saves
    only the owner's and Claude's comments to a file, and the model can't fetch
    comments itself.
  - Result: strangers, collaborators and bots (Dependabot) can't run the model
    or feed it text. Blocks cost abuse and most prompt injection.
- **No GitHub expressions in `run:`:** values go through `env:`, so model
  output can't become shell code. `tests/test_workflows.py` enforces it.
- **Limits:** `timeout-minutes` on every job; `concurrency` with
  `cancel-in-progress` on the review jobs. A stuck run can't burn tokens
  forever.
- **Auth:** OAuth token in the `CLAUDE_CODE_OAUTH_TOKEN` secret. Not in the
  prompt, not in the repo.
- **Right-sized models:** Haiku for labels, Sonnet for reviews and summaries.

## 3. Claude Code Review

- **File:** `.github/workflows/claude-code-review.yml`
- **What it does:** reviews each non-draft PR. Posts inline comments plus one
  summary comment.
- **Model:** `claude-sonnet-5-5`

**Guardrails**

- Hallucination:
  - Prompt says: post only high-signal findings, re-check each one against the
    code, drop any it's not sure of.
  - It must **prove** findings with real tools: `ruff`, `shellcheck`,
    `yamllint`, `actionlint`, `zizmor --offline`, `pytest` on the touched
    suites.
  - It reads existing comments first, so it won't repeat a finding.
  - Explicit "do NOT flag" list: style nits, speculation, unchanged code.
- Prompt injection:
  - Only the owner's own PRs reach it (see section 2).
  - Read-only: no Edit/Write, no web.
- Excess agency:
  - `pull-requests: read` only. Comments go out through the action's inline
    comment tool and one pinned `gh pr comment ... --edit-last` command.
  - No `gh api`, and no `git` command that can write a file.
- Unreviewed change:
  - **Report only.** It can't approve, block, or merge. It's not a required
    check on `main`.
  - Deterministic checks (CI lint/tests, CodeQL, Trivy, gitleaks, zizmor) are
    the real gate.

**Known gaps**

- `pytest` runs PR code on the runner. Safe today only because the PR must be
  the owner's own.
- A model can still miss bugs (false negatives). Treat it as a second pair of
  eyes, not a gate.

## 4. Claude Security Review

- **File:** `.github/workflows/claude-security-review.yml`
- **What it does:** security-only review of each non-draft PR into `main`.
- **Model:** `claude-sonnet-5-5`, `--effort low` (trial, to keep cost down)

**Guardrails**

- Hallucination:
  - Only changed code. Only findings it's "confident are real and exploitable".
  - Each finding needs a severity, how it's exploited, and a fix. Vague claims
    are harder to write.
  - Re-check each finding before posting; drop unsure ones.
- Prompt injection / excess agency:
  - Same owner-only trigger and read-only tools as the code review.
  - Fewer tools than the code review: no linters, no `pytest`, so it never
    runs PR code.
- Unreviewed change:
  - Report only. CodeQL, Ruff Bandit rules, Trivy and gitleaks are the
    required security gates.

**Known gaps**

- Low effort means it can miss real issues. It's a trial, not a gate.

## 5. Claude Labeler

- **File:** `.github/workflows/claude-labeler.yml`
- **What it does:** picks exactly one label for each new PR. Release Drafter
  sorts release notes by that label.
- **Model:** `claude-haiku-5-5` (cheapest; simple task)

**Guardrails**

- Hallucination:
  - Must pick from `gh label list`. A made-up label name makes
    `gh pr edit --add-label` fail, so the job fails instead of creating a label.
  - Structured output: `--json-schema` with one `label` string. No free text.
- Excess agency:
  - Claude itself can't change the PR. It only has `gh label list`,
    `gh pr view`, `gh pr diff`.
  - A separate, non-AI step applies the label. So Claude can never add more
    than one label, or touch anything else.
  - The label reaches the shell through `env:` and is quoted (`"$LABEL"`),
    so it can't inject shell commands.
- Prompt injection:
  - Owner-only trigger. Skips PRs that already have a label.

**Known gaps**

- The "never pick wontfix, duplicate, ..." rule is only in the prompt. If it
  picks one, the label is wrong but harmless; fix it by hand.

## 6. Release notes summary

- **Files:** `.github/workflows/rel-notes-summary.yml`, called by
  `.github/workflows/rel-prod.yml`
- **What it does:** writes a 3-5 bullet summary of changes since the last
  `v*` tag. It goes at the top of the release notes.
- **Model:** `claude-sonnet-5-5`

**Guardrails**

- Prompt injection:
  - `release_version` must match `^[0-9]+\.[0-9]+\.[0-9]+$` before use.
  - The prompt only gets two commit SHAs (BASE, HEAD), never raw user text.
  - Trigger is `workflow_dispatch` / `workflow_call` only: the owner starts it.
- Excess agency:
  - Read-only tools: `Read`, `Glob`, `Grep`, `git log/diff/show`. No `gh`,
    no web, no edits.
  - The job has `contents: read`. Only the separate `check` and `publish`
    jobs in `rel-prod.yml` have `contents: write`, and they have no AI in
    them.
- Hallucination / bad output:
  - Structured output (`--json-schema` with a `summary` field).
  - An empty summary fails the job.
  - If the summary job fails, `rel-prod.yml` publishes the normal notes with a
    warning. AI failure never blocks a release.
- Secret leak:
  - Prompt says never repeat secrets, IP addresses or subscription IDs.
  - gitleaks and secret scanning already keep secrets out of the diff.
- Tests: `tests/test_rel_notes_summary_workflow.py` and
  `tests/test_rel_prod_workflow.py` check read-only tools, least privilege,
  timeouts, version check and the fallback.

**Known gaps**

- Commit messages include text from Dependabot (upstream changelogs). That
  text is the one input not written by the owner.
  - Impact is low: the model can only return text, and has no write tools.
- The summary is published in the same run, without a human preview.
  - Workaround: run `rel-notes-summary.yml` by hand first to preview it.
- "Never repeat secrets" is a prompt rule, not a filter.

## 7. Software factory (local, `/factory`)

- **Where:** `.claude/skills/factory/` and `.claude/agents/`. Runs on the
  owner's workstation, not in GitHub Actions.
- **What it does:** turns a GitHub issue into a merged PR.
  - spec-writer → builder → 4 reviewers (security, UX, UI, code) → approver →
    PR + CI → merge.
- Docs: `docs/how-to/software-factory/use-the-software-factory.md`,
  `docs/ref/8-software-factory.md`.

**Guardrails**

- Script decides, not the model:
  - `factory.py` is a state machine. It picks every next step. The
    orchestrator model never works out a step itself.
  - Each agent writes one file with a fixed first line
    (`VERDICT: PASS/CHANGES`, `APPROVE/ESCALATE`). The script reads the file,
    not the agent's reply.
- Hallucination ("it says the tests pass"):
  - `build_problems()` checks facts by script, not by trusting `build.md`:
    - worktree is clean, branch has commits, title is conventional
    - every acceptance criterion is listed
    - no `*.env`, `*.tfvars` or `backend.hcl` files
    - `gitleaks` finds no secret on the branch
    - `check.sh` (CI's lint and tests, same pinned tools) passes
  - Builder writes tests first and ticks a criterion only against a test it
    saw pass.
  - Separate reviewer agents (fresh context) check the builder's work.
    Code reviewer re-runs `check.sh` itself.
  - UI/UX reviewers must render the page. "Never PASS a change you didn't
    render."
  - `make dsv-e2e` browser tests run before merge when the app changes.
  - Merge waits for GitHub's **required** CI checks.
- Excess agency:
  - Builder works only in its own git worktree on `factory/<job-id>`. It never
    pushes or touches `main`; the script does.
  - Reviewers and approver have no Edit tool and "don't change code".
  - Retry limits: `MAX_ROUNDS = 2`, `MAX_TRIES = 2`, `MAX_PR_FIXES = 2`, then a
    human. No endless loops.
  - Max 3 jobs at once.
- Unreviewed change to production:
  - `PROTECTED` paths always stop at `needs-human`, no approver:
    `.github/`, `infra/`, `deploy/`, `scripts/`, `src/dsv-db/`, Dockerfiles,
    `docker-compose*.yml`, `requirements*.txt`.
  - A draft PR opens so the human sees the diff. Only `/factory approve`
    merges it.
  - Approver is told to ESCALATE when unsure.
- Prompt injection:
  - PR comments: only `TRUSTED_REVIEWERS` (the Claude bot and the owner)
    reach the builder. Anyone else's comment stops the job at `needs-human`.
  - The backlog only takes issues with the `factory` label. Only people with
    triage access can add labels (today: only the owner).
  - `fx` passes each argument through `$`, which quotes it, so feature text
    can't run as shell.
- Cost:
  - Each job's API cost is tracked in `factory/jobs/<job-id>/cost.md`.
  - Models picked per role: Opus for spec, build, approve; Sonnet for most
    reviews.

**Known gaps**

- **Issue comments:** the spec-writer reads the issue's comments
  (`gh issue view --json comments`). Anyone on GitHub can comment on a public
  issue. A stranger's comment could steer the spec.
  - Today's backstops: 4 reviewers, script checks, required CI, and protected
    paths go to a human.
  - Fix idea: filter comments to `TRUSTED_REVIEWERS`, like PR comments.
- **Local permissions:** agents run with the local Claude Code allow-list,
  which is broad (`curl`, `docker`, `git`, some `az` commands). A hijacked
  agent could use them.
  - Fix idea: a tighter allow-list or a sandbox for factory agents.
- **No human review for non-protected changes:** `main` needs 0 approvals.
  Changes to `src/dsv-app/`, `docs/` and tests can merge with only AI
  reviewers plus CI. This is a deliberate trade-off for a solo project.

## 8. Interactive Claude Code sessions

- **What:** the owner builds and runs the repo with Claude Code (README §6).
- **Guardrails** (`.claude/CLAUDE.md` and `.claude/rules/`):
  - Secrets: never commit `*.env`, secret `*.tfvars` or `backend.hcl`.
  - Azure: no `az` writes or `terraform apply` on stg/prod. Claude writes a
    script to `/tmp`; the owner reads and runs it.
  - Testing: only on `localhost:8080`, never on `https://dinesafeviz.com`.
  - Issues are public: Claude shows the plan and waits for OK; no secrets,
    subscription IDs or IPs in issues.
  - Process: state assumptions, ask when unsure, surgical changes, verify with
    tests before saying done.
  - Fact-checking: use official docs (Microsoft Learn MCP, Context7) instead
    of memory.
- Plus every PR still goes through CI and the AI reviews above.

**Known gaps**

- These are prompt rules. Claude follows them, but they are not hard blocks.
  The hard blocks are CI, branch rules, secret scanning and the local
  permission prompts.

## 9. Summary

| Use | Model | Can it change things? | Who can trigger | Hard backstop |
|---|---|---|---|---|
| Code review | Sonnet | Comments only | Owner's own PRs | Required CI checks |
| Security review | Sonnet (low) | Comments only | Owner's own PRs | CodeQL, Trivy, gitleaks |
| Labeler | Haiku | No (script applies label) | Owner's own PRs | `gh` rejects unknown labels |
| Release summary | Sonnet | No (returns text) | Owner (manual) | Version regex, fallback to plain notes |
| Software factory | Opus / Sonnet | Yes, in a worktree | Owner (`/factory`) | Script gates, CI, human for protected paths |
| Claude Code sessions | Owner's choice | Yes, locally | Owner | Permission prompts, CI, branch rules |
