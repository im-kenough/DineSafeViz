# Continuous integration

The GitHub Actions workflows: what starts them, what they check, and what they publish.

- To run the checks yourself, see [Test locally before you push](../how-to/test/local-testing.md).
- For why the pipeline works this way, see [About the delivery pipeline](../explanations/delivery-pipeline.md).

## Workflows

Everything is in `.github/workflows/`.

### Checks

| File | Runs on | Does |
| --- | --- | --- |
| `ci.yml` | PR, push to `main`, `v*` tag, manual | Lints, tests, builds and scans. On a push, also publishes the images and deploys to stg |
| `code-scanning.yml` | PR, push to `main`, weekly, manual | CodeQL, plus Trivy reports on IaC and dependencies |
| `dast.yml` | PRs that change the app, push to `main`, weekly, manual | [OWASP ZAP](9-testing.md#dast-owasp-zap) scan of a throwaway stack |
| `rescan-images.yml` | Weekly, manual | Rescans published and upstream images for new vulnerabilities |
| `claude-code-review.yml`, `claude-security-review.yml`, `claude-labeler.yml` | The owner's PRs | [AI reviews and labels](../explanations/ai-usage-and-guardrails.md) |

### Releases and operations

| File | Runs on | Does |
| --- | --- | --- |
| `release-drafter.yml` | Push to `main` | Rebuilds the draft release notes |
| `rel-promote.yml` | Manual | Tags `main`, runs CI on the tag, then starts `rel-deploy.yml` |
| `rel-deploy.yml` | `rel-promote.yml`, manual | Waits for approval, then deploys a version to `prod01` |
| `rel-prod.yml` | Manual | Publishes the draft release |
| `rel-notes-summary.yml` | `rel-prod.yml`, manual | Has Claude summarize the release |
| `vm-power.yml` | Nightly for `stg01`, manual | [Starts or deallocates a VM](../how-to/deploy/vm-power.md) |

CodeQL's default setup must stay off in the repository settings. While it's on, GitHub rejects the uploads from `code-scanning.yml`.

## Jobs in `ci.yml`

```mermaid
flowchart LR
    lint[lint] --> publish
    secret[secret-scan] --> publish
    iac[iac-scan] --> publish
    test["test<br/>3 suites"] --> publish
    scan["build-scan<br/>2 images"] --> publish["publish-images"]
    publish --> stg["deploy-stg<br/>main only"]
    changes[changes] -->|app changed| e2e["e2e<br/>browser tests"]
    review["dependency-review<br/>PRs only"]
```

| Job | Name in GitHub | Fails on | Required to merge |
| --- | --- | --- | --- |
| `lint` | `Lint` | Findings from Ruff (with Bandit security rules), shellcheck, yamllint, actionlint or zizmor | Yes |
| `secret-scan` | `Secret scan` | A secret anywhere in the git history (gitleaks) | Yes |
| `iac-scan` | `IaC scan` | `CRITICAL` misconfigurations (Trivy), or Dockerfile warnings (hadolint) | Yes |
| `test` | `Test (repo)`, `Test (dsv-app)`, `Test (dsv-pipeline)` | A failing pytest test | Yes |
| `dependency-review` | `Dependency review` | A new dependency with a `high` or `critical` advisory | Yes |
| `build-scan` | `Build and scan (dsv-app)`, `Build and scan (dsv-pipeline)` | A failed build, or a `CRITICAL` vulnerability that has a fix | Yes |
| `changes` | `Detect app changes` | n/a. Decides whether `e2e` runs | No |
| `e2e` | `Browser tests` | A broken user flow. Skipped, which counts as passed, when the app didn't change | Yes |
| `publish-images` | `Publish images` | A failed push or signature. Skipped on PRs | No |
| `deploy-stg` | `Deploy main to stg` | A failed deploy. Skipped if the VM is off | No |

- CodeQL is required too: it blocks on errors, and on security alerts rated `high` or above.
- An app change is one in `src/`, `scripts/`, `deploy/`, `docker-compose*` or `tests/e2e/`.
- Rulesets match a check by its job name. To rename a job, update the ruleset (`force-pr-force-checks` or `browser-tests`) in the same PR.

### Settings and exceptions

| Tool | Settings | To accept a finding |
| --- | --- | --- |
| Ruff | `ruff.toml` | `# noqa: <rule>` on the line, with the reason |
| shellcheck | `.shellcheckrc` | A `disable` comment, with the reason |
| yamllint | `.yamllint` | Same file |
| gitleaks | None | Add its fingerprint to `.gitleaksignore` |
| zizmor | None | Add `zizmor.yml` to `.github/`, with the reason |
| Trivy IaC | None | `#trivy:ignore:<ID>` on the resource, with the reason |
| ZAP | `.zap/rules.tsv` | Same file |

No workflow that publishes images uses the pip cache, because a poisoned cache could pass the checks.

## Images

CI builds two images for `linux/amd64`. The other images in the stack come from [upstream](20-dependencies.md#container-images).

| Image | Built from |
| --- | --- |
| `ghcr.io/im-kenough/dsv-app` | `src/dsv-app` |
| `ghcr.io/im-kenough/dsv-pipeline` | `src/dsv-pipeline` |

### Tags

| Trigger | Tags pushed | Deployed with |
| --- | --- | --- |
| Pull request | None | Not deployed |
| Push to `main` | `main`, `sha-<7 characters>` | `deploy.sh stg01 main` |
| Tag `v0.10.0` | `0.10.0`, `0.10` | `deploy.sh prod01 v0.10.0` |

- There's no `latest` tag.
- `X.Y.Z` is pushed once and never replaced. A rerun pushes nothing and still passes.
- `deploy.sh` uses the `sha-` or `X.Y.Z` tag, never the moving ones.

### Scans, signatures and reports

| What | Tool | When |
| --- | --- | --- |
| Gate on fixable `CRITICAL` vulnerabilities | Trivy | Every build |
| Full report to **Security** > **Code scanning** | Trivy | Every push |
| List of packages (SBOM), as SPDX JSON | Syft | Every push |
| Signed build provenance and SBOM | `actions/attest` | Every push |
| Signature check before a deploy | `scripts/verify-images.sh` | Every stg and prod deploy from GitHub |
| Rescan of the `main` tag, the latest release and every upstream image | Trivy, and Grype for `dhi.io` images | Weekly |

## Release notes

`release-drafter.yml` keeps one draft release up to date. The labels on merged PRs decide the section and the next version:

| Label | Next version |
| --- | --- |
| `breaking`, `major` | Major |
| `feature`, `enhancement` | Minor |
| `fix`, `bug`, `infosec` | Patch |

To publish a release, see [Deploy to prod](../how-to/deploy/deploy-prod.md).

## Known limits

- **Pull requests from forks can't pass.** GitHub gives them no secrets, so jobs that pull from `dhi.io` fail. To accept one, read its changes, push the branch to this repository, and open the PR from there.
- **Don't bulk-delete untagged images in GHCR.** Some are the signatures of images still in use.
- **No Markdown linting.** `pytest tests` checks the links and paths on some pages only.
- **Some pins need a bump by hand.** See [Dependencies](20-dependencies.md#what-dependabot-doesnt-update).
