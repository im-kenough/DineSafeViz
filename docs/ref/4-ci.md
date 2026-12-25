# Continuous integration

This page gives a high-level view of how DineSafeViz checks code before it
merges, builds, scans, and publishes its container images, and tracks
dependencies and releases.

## Overview

The key CI tasks of DineSafeViz are to:
1. Lint, test, and security-check every pull request before it merges
2. Build and scan the owned images on every pull request
3. Publish scanned images to GitHub Container Registry (GHCR) for deploys
4. Rescan published and upstream images for newly disclosed vulnerabilities
5. Keep dependencies current and draft release notes

`scripts/deploy.sh` on each VM pulls the published images. `ci.yml` runs it on
stg after every push to `main`. `rel-deploy.yml` runs it on prod for a release,
after you approve it.

## Workflows

All automation lives in `.github/`. There are several workflows and one
Dependabot configuration. Each file name matches its workflow name in the
Actions tab. CodeQL runs from `code-scanning.yml`, so GitHub's
CodeQL default setup must stay off. While it's on, GitHub rejects the
workflow's uploads.

| File                                    | Name            | Triggers                           | Does                                                  |
| --------------------------------------- | --------------- | ---------------------------------- | ----------------------------------------------------- |
| `.github/workflows/ci.yml`              | CI              | PR, push to `main`, `v*` tag, manual | Lints, tests, reviews new dependencies, and builds and scans the owned images; on a push or manual run, publishes them |
| `.github/workflows/code-scanning.yml`   | Code scanning   | PR, push to `main`, weekly, manual | Runs CodeQL; on push and weekly, reports every Trivy IaC finding |
| `.github/workflows/rescan-images.yml`   | Rescan images   | Weekly, manual                     | Rescans the published and pinned upstream images      |
| `.github/workflows/dast.yml`            | DAST            | App PRs, push to `main`, weekly, manual | Starts the stack on the runner and runs the OWASP ZAP baseline scan ([Testing](9-testing.md)) |
| `.github/workflows/release-drafter.yml` | Release drafter | Push to `main`                     | Rebuilds the draft release notes                      |
| `.github/workflows/rel-notes-summary.yml` | Release notes summary | Manual, called by the release flow | Has Claude write a short grouped summary of the changes since the last `v*` tag |
| `.github/workflows/rel-promote.yml`     | Release promote | Manual (`release_version`)         | Checks the version against `VERSION.txt` on `main`, tags `main` as `vX.Y.Z`, starts `ci.yml` on the tag, and starts `rel-deploy.yml` once CI passes |
| `.github/workflows/rel-deploy.yml`      | Release deploy  | Started by `rel-promote.yml`, manual (`release_version`) | Shows the tag's commit, waits for your approval, snapshots the prod01 VM's OS disk, then deploys that version to it |
| `.github/workflows/rel-prod.yml`        | Release prod    | Manual (`release_version`)         | Checks the tag, draft and images exist, adds the summary, and publishes the draft release |
| `.github/dependabot.yml`                | n/a             | Weekly                             | Opens PRs for outdated dependencies                   |

## Pre-merge checks

Every PR runs a set of free checks. Together they cover linting, tests,
static analysis (SAST), and dependency scanning (SCA). Each one fails the PR
when it finds a problem, so it can be a required check on `main`.

A PR lists each check as `<workflow> / <job>`, for example `CI / Lint`. The
ruleset requires the check by its job name alone, so renaming a job in
`ci.yml` means updating the `force-pr-force-checks` ruleset in the same PR.
`Lint`, `Secret scan`, `IaC scan`, the three `Test (<suite>)` legs,
`Dependency review`, and both `Build and scan` legs are required.

| Check                         | Where               | Tool                    | Fails on                                           |
| ----------------------------- | ------------------- | ----------------------- | -------------------------------------------------- |
| `Lint`                        | `ci.yml`            | Ruff, shellcheck, yamllint, actionlint, zizmor | Python errors, likely bugs, Bandit security rules, shell bugs, invalid YAML or workflows, insecure workflows |
| `Secret scan`                 | `ci.yml`            | gitleaks                | Secrets in git history                             |
| `IaC scan`                    | `ci.yml`            | Trivy config, hadolint  | `CRITICAL` IaC misconfigurations, Dockerfile warnings |
| `Test (<suite>)`              | `ci.yml`            | pytest                  | Any failing test in that suite (`repo`, `dsv-app`, `dsv-pipeline`) |
| `Dependency review`           | `ci.yml` (PRs only) | Dependency review       | A new dependency with a `high` or `critical` advisory |
| `Build and scan (<image>)`    | `ci.yml`            | Docker Buildx, Trivy    | A Dockerfile that doesn't build, or fixable `CRITICAL` vulnerabilities in an image |
| `Browser tests`               | `ci.yml` (required; runs on app changes only) | pytest-playwright, Chromium | A broken user flow on the CI dataset ([Testing](9-testing.md)) |
| `CodeQL (<language>)`         | `code-scanning.yml` | CodeQL                  | Python and Actions alerts, set in the ruleset      |
| `Trivy IaC`                   | `code-scanning.yml` (push, weekly) | Trivy config | Never fails; reports every severity      |

- **Lint:** `ruff.toml` lists the rules explicitly, so a Ruff upgrade can't
  change them. Tests are exempt from the Bandit (`S`) rules, because they run
  local commands and use throwaway passwords. When a finding is a false
  positive in app code, suppress it on that line with `# noqa: <rule>` and a
  comment that says why. `.shellcheckrc` lets shellcheck follow the `lib.sh`
  that the scripts source. `.yamllint` turns off the line-length and
  document-start rules, and skips the Ansible Vault file. hadolint fails on
  warnings and errors. Its info-level notes only appear in the log.
- **Secrets:** gitleaks scans the full git history, not just the PR's diff.
  Reviewed false positives are fingerprinted in `.gitleaksignore`. The same
  scan runs as a local pre-commit hook after `pre-commit install`.
- **Workflows:** zizmor audits the workflows and `dependabot.yml` for
  security issues. No findings are accepted. To accept one, add a
  `.github/zizmor.yml` with the reason. `ci.yml` doesn't use the pip cache,
  because zizmor flags caches in a workflow that publishes.
- **IaC:** Trivy config fails on `CRITICAL` Terraform and Dockerfile
  misconfigurations. `code-scanning.yml` reports every severity to
  **Security > Code scanning**.
- **Test:** the three suites run as separate `Test (<suite>)` legs, because each has its own
  `conftest.py` and helper modules. The database tests start the real Postgres
  image on the runner, the same way they do locally.
- **Tool versions:** Ruff, shellcheck, yamllint, actionlint, and zizmor are
  pinned in `requirements-ci.txt`, and CI uses Python 3.14 to match the
  Dockerfiles. hadolint and gitleaks run from their official images, pinned
  by digest. Dependabot doesn't update those images, so bump them by hand.

To run the same checks locally:

```bash
pip install -r requirements-ci.txt -r src/dsv-app/requirements.txt \
  -r src/dsv-app/requirements-dev.txt -r src/dsv-pipeline/requirements.txt
ruff check .
source scripts/ci-checks.sh && lint_shell
yamllint .
actionlint
zizmor .
docker run --rm -v "$PWD:/repo" -w /repo ghcr.io/gitleaks/gitleaks:v8.30.1 \
  git --redact .
docker run --rm -v "$PWD:/repo" -w /repo aquasec/trivy:0.76.0 \
  config --severity CRITICAL --exit-code 1 .
for f in src/*/Dockerfile; do
  docker run --rm -i ghcr.io/hadolint/hadolint:v2.15.1-debian \
    hadolint --failure-threshold warning - < "$f"
done
pytest tests && pytest src/dsv-app/tests && pytest src/dsv-pipeline/tests
```

## Local checks before a push

- `scripts/local-ci.sh` runs the Lint and Test jobs' main commands on the workstation (`make dsv-local-ci`, or the pre-push hook).
  - Lint: Ruff, shellcheck, yamllint, actionlint, zizmor. The Secret scan (gitleaks) and IaC scan (Trivy config, hadolint) jobs aren't in it; run them by hand with the commands above.
  - Test: the three pytest suites, one after another (CI runs them as parallel `Test (<suite>)` legs).
  - `--no-e2e` skips the browser tests.
  - Skips every check when only `README.md`, `.zap/rules.tsv` or `.gitleaksignore` changed since `origin/main`. CI still runs them on the PR.
  - `docs/` changes still run the checks: `pytest tests` checks docs links, paths and that no IDs are in them.
- Adds browser tests on real data (`scripts/e2e.sh run`) when a change touches `src/`, `scripts/`, `deploy/`, `docker-compose*` or `tests/e2e/`.
  - Locally they use the dev DB snapshot, which never leaves the workstation. The `Browser tests` job in `ci.yml` runs them on GitHub against the committed CI dataset.
- Why: faster feedback. The repo is public, so its Actions minutes are free; the gain is minutes, not money.
- How to use it: [Test locally before you push](../how-to/test/local-testing.md).

## Images

`ci.yml` builds two images. Upstream images (nginx, Postgres, Grafana, and
cloudflared) are pinned by tag and digest in the Compose files and are never
rebuilt.

| Image                             | Build context      |
| --------------------------------- | ------------------ |
| `ghcr.io/im-kenough/dsv-app`      | `src/dsv-app`      |
| `ghcr.io/im-kenough/dsv-pipeline` | `src/dsv-pipeline` |

`ci.yml` has ten jobs. Which jobs run depends on the trigger. The Actions UI
shows the display name in parentheses. The job ID before it is what `needs:`
refers to:

| Job                                   | Runs on                                    | Does                                                         |
| ------------------------------------- | ------------------------------------------ | ------------------------------------------------------------ |
| `lint` (Lint)                         | PR, push                                   | Runs the linters and zizmor                                  |
| `secret-scan` (Secret scan)           | PR, push                                   | Scans the full git history with gitleaks                     |
| `iac-scan` (IaC scan)                 | PR, push                                   | Trivy config full table and `CRITICAL` gate, and hadolint    |
| `test` (Test (<suite>))               | PR, push                                   | Runs one pytest suite per matrix leg: `repo`, `dsv-app`, `dsv-pipeline` |
| `changes` (Detect app changes)        | PR, push                                   | Sets `app=true` when `src/`, `scripts/`, `deploy/`, `docker-compose*` or `tests/e2e/` changed |
| `e2e` (Browser tests)                 | PR, push, when `changes` says `app=true`   | Runs `scripts/e2e.sh run --ci-dataset`; uploads `tests/e2e/.artifacts/` on failure |
| `dependency-review` (Dependency review) | PR                                       | Reviews new dependencies                                     |
| `build-scan` (Build and scan)         | PR, push                                   | Builds each image for `linux/amd64`, scans it with Trivy; on a push, makes its SBOM and saves both as a 1-day artifact |
| `publish-images` (Publish images)     | Push, after `lint`, `secret-scan`, `iac-scan`, `test`, and `build-scan` pass | Pushes the image `build-scan` scanned to GHCR, and signs its provenance and SBOM |

On a PR, the publish job shows as skipped.

### Build and scan: gate every build

The `build-scan` job builds each image locally and runs Trivy against it before
anything is pushed.

- **Gate:** the job fails on `CRITICAL` vulnerabilities that have a fix.
  `HIGH` and below, and anything without a fix, never fail the build.
- **Report:** on pushes, a second Trivy pass uploads every severity as SARIF
  to **Security > Code scanning**. On PRs, only the gate's table appears, in
  the job log.
- **Cache:** layers go to the GitHub Actions cache, scoped per image.
- **SBOM:** on a push, Syft (`anchore/sbom-action`) lists every package in the
  scanned image, as SPDX JSON.
  - The package maintainers' names and emails (`supplier` and `originator`)
    are removed, because the signed SBOM is public for good.
- **Handover:** on a push, the scanned image, its tags and its SBOM are saved as a
  workflow artifact. `publish-images` pushes that image and never builds one.

### Publish: push deployable tags

The `publish-images` job runs only on pushes, and only after `lint`, `test`,
and `build-scan` pass for both images. A `v*` tag doesn't go through a PR, so this is what
keeps an unlinted or untested commit out of GHCR. There's no `latest`.

An `X.Y.Z` tag is pushed once. If it's already in GHCR, a rerun pushes and signs
nothing, and still passes.

| Trigger        | Tags pushed           | Deployed with           |
| -------------- | --------------------- | ----------------------- |
| Pull request   | None                  | Not deployed            |
| Push to `main` | `main`, `sha-<7>`     | `deploy.sh stg main`    |
| Tag `v0.5.0`   | `0.5.0`, `0.5`        | `deploy.sh prod v0.5.0` |

`deploy.sh stg main` resolves `origin/main` to a commit and pulls the matching
`sha-` tag, never the moving `main` tag. Before it changes anything, it
checks that both images exist in GHCR. If `ci.yml` hasn't finished, the
deploy stops.

### Sign: prove where an image came from

After the push, `publish-images` signs the image's digest twice with
`actions/attest`:

- **Build provenance:** the repository, workflow, commit and run that built it
- **SBOM:** the package list from `build-scan`

How it works:

- The signatures go to GitHub, to GHCR next to the image, and to Sigstore's
  public log. They can't be deleted from the log.
- Only the workflow signs. Never sign by hand: it can put a personal email in
  the public log.
- `X.Y.Z` is pushed after both signatures, so a published release is always
  signed.

### Verify: deploy only signed images

`deploy-stg` and `rel-deploy.yml` run `scripts/verify-images.sh` on the GitHub
runner before they touch the VM. It stops the deploy unless `ci.yml` signed the
provenance of both images, and built them from the commit being deployed.

- The verified digests go to `deploy.sh` on the VM. It stops if GHCR now
  returns different ones.
- For prod, the commit you approved goes there too. `deploy.sh` stops if the tag
  names another one.
- Versions up to 0.9.0 are from before signing. `rel-deploy.yml` deploys them
  with a warning, so a rollback still works.
- Running `deploy.sh` by hand on a VM skips verification.

To check an image yourself:

```
gh attestation verify oci://ghcr.io/im-kenough/dsv-app:main -R im-kenough/DineSafeViz \
  --signer-workflow im-kenough/DineSafeViz/.github/workflows/ci.yml
```

### Rescan: catch new vulnerabilities

New vulnerabilities are published after an image is built. Every Monday at
06:17 UTC, or on demand, `rescan-images.yml` runs two jobs. `list-images`
builds the scan list from:

- The `main` tag of both owned images
- The latest published release tag of both owned images
- Every pinned upstream image in `docker-compose.yml` and
  `docker-compose.vm.yml`

`rescan` scans each one and uploads the results to code scanning. Trivy scans
the owned images. Grype scans the `dhi.io` ones, because
[Trivy can't read all of them](20-dependencies.md#docker-hardened-images-login).
It never fails the run. Read the findings in **Security > Code scanning**.

## Releases

Release notes build up automatically. They go public only through `rel-prod`.

On every push to `main`, `release-drafter.yml` regenerates one draft
release. PR labels set the section (for example, `fix` goes to
**Bug Fixes**) and the next version (`breaking` is major, `feature` is
minor, and `fix` or `infosec` is patch).

To release (steps in [Deploy to prod](../how-to/deploy/deploy-prod.md)):

1. Merge a release PR. It bumps `src/dsv-app/VERSION.txt` and `dsv_ref` in
   `infra/ansible/dsv/inventories/prod01/group_vars/all.yml`.
2. Run `rel-promote.yml` with `release_version` (like `0.9.0`).
   - It checks the format, that `VERSION.txt` on `main` matches, and that
     the tag doesn't exist yet.
   - Then it tags `main` as `vX.Y.Z` and starts `ci.yml` on the tag, which
     pushes the `X.Y.Z` and `X.Y` images.
   - It never moves a tag. If CI fails, fix it on `main` and release a new
     patch version.
   - When CI passes, it starts `rel-deploy.yml`.
3. Approve the `rel-deploy.yml` run, then check the site.
4. Run `rel-prod.yml` with the same `release_version`: it checks the tag,
   the draft and both images exist, puts the `rel-notes-summary.yml` summary
   on top of the notes, and publishes the draft.
   - If the summary fails, it still goes ahead, without the summary.

## Dependency updates

Dependabot opens grouped PRs every week, one for minor and patch updates per
ecosystem. Each PR goes through `ci.yml` like any other PR.

| Ecosystem        | Location                          | Updates                                       |
| ---------------- | --------------------------------- | --------------------------------------------- |
| `pip`            | Root, `src/dsv-app`, `src/dsv-pipeline` | `requirements*.in` packages and their `.txt` locks, including CI lint tools |
| `docker`         | `src/dsv-app`, `src/dsv-pipeline` | Dockerfile base images                        |
| `docker-compose` | Repository root                   | Pinned upstream images in both Compose files  |
| `github-actions` | `.github/workflows`               | Action SHA pins and their version comments    |

Major Postgres updates are ignored. Moving to a new major version needs a data
migration, not just a new tag.

Every ecosystem has a 7-day cooldown: Dependabot waits a week after a release
before proposing it, so a hijacked version is likely pulled first. Security
updates ignore the cooldown.

## Known limits

These limits follow from the current workflows.

- **No Markdown linting.** The linters cover Python, shell, YAML, workflows,
  and Dockerfiles only.
- **amd64 only.** Images are built for `linux/amd64`, the VM's architecture.
- **Signing needs GitHub and Sigstore.** If either is down, publishing and
  deploying stop. Rerun later.
- **Keep untagged versions in GHCR.** Some are signatures of images still in
  use, so don't bulk-delete them.
- **Pull requests from forks can't pass.** GitHub gives them no secrets, so
  `Test (repo)`, `Browser tests` and the ZAP scan can't log in to `dhi.io`.
  - Skipping those checks instead would let untested code merge.
  - To accept one, read its changes first, because they'll run with this repo's
    secrets. Then push the branch to this repo and open the pull request from there.

## Out of scope

This page doesn't cover the deploy steps. See
[Deploy to prod](../how-to/deploy/deploy-prod.md) and
[Continuous delivery to stg](../how-to/deploy/continuous-delivery-stg.md). For
the older design, see
[CI and CD for the Azure VM deployment](../../docs/archived/docs/explanation/azure-vm/ci-cd.md).
For the security controls at each stage, see [DevSecOps](5-devsecops.md).
