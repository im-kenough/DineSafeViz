# Security controls

Every security check and control, by delivery stage, with the known gaps. All the tools are free.

- For how the workflows run, see [Continuous integration](4-ci.md).
- For why the pipeline is built this way, see [About the delivery pipeline](../explanations/delivery-pipeline.md).

```mermaid
flowchart LR
    code["<b>Code</b><br/>gitleaks hook,<br/>push protection"] --> pr["<b>Pull request</b><br/>lint, SAST, SCA,<br/>secrets, IaC, tests"]
    pr --> build["<b>Build</b><br/>Trivy image gate,<br/>SBOM"]
    build --> release["<b>Release</b><br/>signed images,<br/>locked tags"]
    release --> deploy["<b>Deploy</b><br/>verified signatures,<br/>approval for prod"]
    deploy --> operate["<b>Operate</b><br/>weekly rescans,<br/>OS patching"]
    operate -. new vulnerabilities .-> pr
```

Each stage blocks only on serious problems you can fix. Everything else is reported in **Security > Code scanning**.

## Code

| Control | Tool | Blocks |
| --- | --- | --- |
| Secrets in staged changes | gitleaks and `detect-private-key` pre-commit hooks | The commit |
| Terraform state, plans and secret `.tfvars` files | `.gitignore`, and a pre-commit hook that also stops forced adds | The commit |
| Secrets in pushes | GitHub secret scanning with push protection | The push |
| Changes to `main` | `force-pr-force-checks` ruleset | Anything but a PR with passing checks |
| Rewriting or deleting `main` | `do-not-del` ruleset | Always |
| Moving or deleting `v*` tags | `protect-release-tags` ruleset | Always, for everyone |
| Vulnerability reports | Private vulnerability reporting | n/a |

## Pull request

| Practice | Tool | Blocks on |
| --- | --- | --- |
| Lint and SAST | Ruff with Bandit rules | Any finding |
| SAST | CodeQL (Python, Actions) | Errors, and `high` or higher security alerts |
| Secrets | gitleaks, full git history | Any finding not in `.gitleaksignore` |
| SCA | Dependency review | A new dependency with a `high` or `critical` advisory |
| IaC | Trivy config | `CRITICAL` |
| Dockerfiles | hadolint | Warnings and errors |
| Workflows | actionlint, zizmor | Any finding |
| Shell and YAML | shellcheck, yamllint | Any finding |
| Tests | pytest, browser tests | Any failure |
| DAST | [OWASP ZAP baseline](9-testing.md#dast-owasp-zap) | Nothing. A failed scan shows on the PR, but isn't required |
| AI security review | [Claude](../explanations/ai-usage-and-guardrails.md) | Nothing. Comments only |

## Build

| Practice | How |
| --- | --- |
| Image vulnerabilities | Trivy fails the build on a `CRITICAL` that has a fix |
| Same image all the way | CI pushes the image it scanned. It never rebuilds in between |
| Pinned dependencies | Actions by commit SHA, images by digest, Python packages by hash |
| Least privilege | Permissions are set per job. Checkouts don't keep the git token |
| Smaller attack surface | `pip` is removed from both images. Upstream images are [hardened](20-dependencies.md#container-images) |
| SBOM | Syft lists every package, without the maintainers' names and emails |

## Release

| Practice | How |
| --- | --- |
| Gated publish | Images publish only after lint, the secret and IaC scans, tests and image scans pass |
| Fixed versions | `X.Y.Z` is pushed once and never replaced. There's no `latest` tag |
| Signed images | `actions/attest` signs each image's provenance and SBOM |

## Deploy

| Practice | How |
| --- | --- |
| Signature check | `scripts/verify-images.sh` stops the deploy unless `ci.yml` built both images from the commit being deployed |
| Exact images | `scripts/deploy.sh` runs images by digest |
| Approved commit | A prod approval covers one commit on `main`. The deploy stops if the tag names another |
| Azure login from CI | OIDC, with no stored keys. Each login reaches one environment's VMs. See [Azure resources](6-azure-resources.md) |
| Secrets at runtime | Read from Key Vault into `.env` on every deploy |
| Rotated passwords | Every deploy sets the database and Grafana admin passwords from Key Vault |
| No inbound web ports | Visitors arrive through Cloudflare Tunnel |
| Host hardening | Ansible role `infra/ansible/roles/hardening`: SSH keys only, one admin user, ufw, kernel settings, idle logout |
| Container hardening | Non-root, read-only, no capabilities, separate networks. See [App architecture](2-app-architecture.md#container-hardening) |

## Operate

| Practice | How |
| --- | --- |
| New vulnerabilities in images | `rescan-images.yml`, weekly: Trivy, plus Grype for the `dhi.io` images |
| New vulnerabilities in dependencies | Dependabot alerts and security updates |
| Dependency updates | Dependabot, weekly. See [Dependencies](20-dependencies.md) |
| Repeat code and IaC scans | `code-scanning.yml`, weekly |
| OS patches | Azure Update Manager, weekly. See [Scheduled jobs](7-schedules.md) |

## Known gaps

- **Code**
  - Each clone needs `pre-commit install`. If you skip it, CI still catches a secret, but only after the push.
  - There's no `SECURITY.md` that tells people how to report a vulnerability.
  - Secret scanning for non-provider patterns is off.
- **Build:** some pinned images are [bumped by hand](20-dependencies.md#what-dependabot-doesnt-update).
- **Deploy**
  - Running `deploy.sh` on a VM, or `make deploy-dsv-app`, skips the signature check.
  - The deploy checks the provenance, not the SBOM.
  - Versions up to 0.9.0 aren't signed. `rel-deploy.yml` deploys them with a warning.
- **Operate**
  - There's no monitoring or alerting. Nothing tells you when a health check fails.
  - Findings below each gate are only reported. Review **Security > Code scanning** after each weekly rescan.
