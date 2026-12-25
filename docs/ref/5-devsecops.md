# DevSecOps

This page maps the security controls in DineSafeViz to each stage of the
delivery lifecycle, and flags the known gaps. For how the workflows run, see
[Continuous integration](4-ci.md).

## Overview

Security checks run at every stage from commit to production. Each stage
blocks only on serious, fixable problems and reports everything else to
**Security > Code scanning**. All the tools are free.

```mermaid
flowchart LR
    code[Code<br/>gitleaks hook] --> pr[Pull request<br/>lint, SAST, SCA,<br/>secrets, IaC]
    pr --> build[Build<br/>Trivy image gate]
    build --> release[Release<br/>GHCR, draft release]
    release --> deploy[Deploy<br/>deploy.sh, Key Vault]
    deploy --> operate[Operate<br/>rescans, patching]
    operate -.->|new CVEs| pr
```

## Code

Controls that run on your machine and on the repository itself, before CI.

| Control                    | Tool                                     | Blocks?                  |
| -------------------------- | ---------------------------------------- | ------------------------ |
| Secrets in staged changes  | gitleaks (`.pre-commit-config.yaml`)     | Yes, the commit          |
| Secrets in pushes          | GitHub secret scanning + push protection | Yes, the push            |
| Changes to `main`          | `force-pr-force-checks` ruleset          | Yes, needs a PR + checks |
| History rewrites, deletion | `do-not-del` ruleset                     | Yes                      |
| Moving, deleting `v*` tags | `protect-release-tags` ruleset           | Yes, for everyone        |
| Vulnerability reports      | Private vulnerability reporting          | n/a                      |

**Gaps:**

- The pre-commit hook is opt-in. Each clone needs `pre-commit install`. CI
  rescans the history, so a skipped hook fails later, at the PR.
- The Packer seed VM's SSH password is committed in
  `infra/archived/rug/packer/ubuntu-seed.pkr.hcl`. It's accepted in `.gitleaksignore`.
- There's no `SECURITY.md` telling reporters how to report a vulnerability.
- Secret scanning for non-provider patterns is off.

## Pull request

Every PR runs these checks. The `CI` workflow's `Lint`, `Test`,
`Dependency review`, and `Build and scan` checks are required by the
ruleset, and CodeQL results are required through its code scanning rule.

| Practice         | Tool                                  | Blocks on                                     |
| ---------------- | ------------------------------------- | --------------------------------------------- |
| Lint + SAST      | Ruff with Bandit rules                | Any finding                                   |
| SAST             | CodeQL (Python, Actions)              | `high` or higher security alerts              |
| Secrets          | gitleaks, full git history            | Any finding not in `.gitleaksignore`          |
| SCA              | Dependency review                     | A new `high` or `critical` dependency         |
| IaC              | Trivy config (Terraform, Dockerfiles) | `CRITICAL` (all severities reported on push)  |
| Dockerfiles      | hadolint                              | Warnings and errors                           |
| Workflows        | actionlint, zizmor                    | Any finding                                   |
| Shell, YAML      | shellcheck, yamllint                  | Any finding                                   |
| Tests            | pytest                                | Any failure                                   |

**Gaps:**

- Trivy config doesn't scan the Packer templates, the Ansible playbooks, or
  the Compose files.
- DAST (OWASP ZAP baseline, `dast.yml`) is passive only and isn't a required
  check yet. See [Testing](9-testing.md#dast-owasp-zap).

## Build

`ci.yml` builds each owned image, scans it, and pushes that same image. It
never rebuilds between the scan and the push.

| Practice              | Tool                                      | Blocks on                       |
| --------------------- | ----------------------------------------- | ------------------------------- |
| Image vulnerabilities | Trivy image scan                          | Fixable `CRITICAL`              |
| Pinned dependencies   | SHA-pinned actions, digest-pinned images  | n/a                             |
| Least privilege       | Per-job `permissions`, no persisted token | n/a                             |
| Smaller attack surface | `pip` removed from `dsv-pipeline`        | n/a                             |
| SBOM                  | Syft, SPDX JSON, without maintainers' names and emails | n/a                |

**Gap:** the hadolint and gitleaks images are pinned by digest outside
Dependabot's reach, so they're bumped by hand.

## Release

A `v*` tag publishes images and the draft release, but only after lint, the
secret and IaC scans, tests, and both image scans pass. That holds even for a tag on a commit that never
went through a PR.

| Practice           | Tool                                  |
| ------------------ | ------------------------------------- |
| Gated publish      | `ci.yml` `publish-images` needs `lint`, `secret-scan`, `iac-scan`, `test`, and `build-scan` |
| Release tags       | `X.Y.Z` is pushed once, never replaced; no `latest` |
| Signed images      | `actions/attest` signs each image's build provenance and SBOM, before `X.Y.Z` is pushed |
| Release notes      | Release Drafter                       |

## Deploy

- **stg:** `ci.yml` deploys every push to `main`, by running
  `scripts/deploy.sh` on the VM through Azure Run Command.
- **prod:** `rel-deploy.yml` snapshots the OS disk, then does the same for a
  release tag. It starts only after the `prod01` environment's reviewer
  approves the run.

| Practice              | Tool                                                     |
| --------------------- | -------------------------------------------------------- |
| Secrets at runtime    | Azure Key Vault, read by `fetch-secrets.sh` into `.env`  |
| Artifact check        | `deploy.sh` stops if either image is missing from GHCR, then runs both by digest |
| Signature check       | `verify-images.sh` stops both workflows unless `ci.yml` built and signed both images from the commit being deployed; `deploy.sh` then runs only the verified digests |
| Approved commit       | The prod approval is for one commit on `main`; `deploy.sh` stops if the tag names another |
| Azure login from CI   | OIDC, no stored keys; the login reaches one env's VMs only, and prod needs approval |
| Rotated passwords     | Every deploy sets the database and Grafana admin passwords from Key Vault |
| No inbound ports      | Cloudflare Tunnel; the Compose stack publishes no ports  |
| Host hardening        | `infra/az/harden-vm.sh` (SSH keys only, ufw, sysctls)    |

**Gaps:**

- Running `deploy.sh` by hand on a VM skips verification. So does an Ansible
  deploy.
- Only the provenance is verified at deploy time, not the SBOM.
- Versions up to 0.9.0 aren't signed. `rel-deploy.yml` deploys them with a
  warning.

## Operate

Controls that keep running after a release.

| Practice                   | Tool                                               |
| -------------------------- | -------------------------------------------------- |
| New CVEs in shipped images | `rescan-images.yml`, weekly rescans to code scanning: Trivy, and Grype for the `dhi.io` images |
| New CVEs in dependencies   | Dependabot alerts and security updates             |
| Dependency freshness       | Dependabot version updates, 7-day cooldown         |
| Recurring SAST, IaC        | `code-scanning.yml`, weekly                        |
| OS patches                 | Azure Update Manager                               |

**Gaps:**

- No runtime monitoring or alerting. The containers have health checks, but
  nothing notifies you when one fails, and the inspections dashboard
  (Grafana) shows data, not system health.
- Findings below each gate are report-only. Review
  **Security > Code scanning** after each weekly rescan.
