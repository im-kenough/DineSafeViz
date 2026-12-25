# Dependencies

This page is the source of truth for the versions DineSafeViz standardizes on
and where its container images come from. Dependabot keeps dependencies
current, and `.github/dependabot.yml` enforces the rules on this page. Other
docs and config comments link here instead of repeating versions.

## Version standards

Use the latest stable or LTS (long-term support) release of each dependency,
within these lines:

- Python 3.14.\* (patch updates only)
- PostgreSQL 18.x (major upgrades need a data migration)
- Alpine 3.24 (the base of the Python, PostgreSQL, and nginx images)
- nginx 1.30.x, the stable branch. Don't use the mainline branch, which has
  odd minor versions such as 1.31.
- Grafana 13.x
- cloudflared (calendar versioned, 2026.x)
- Terraform 1.16, `azurerm` ~> 5.10, `azuread` ~> 3.10, `bpg/proxmox`
- CI lint tools in `requirements-ci.txt`: ruff, zizmor, actionlint-py,
  shellcheck-py, yamllint
- Pre-commit hooks in `.pre-commit-config.yaml`: gitleaks, pre-commit-hooks

## Python packages

Each `requirements*.in` file lists the packages we chose. The `.txt` file
next to it is the lock: every package they need, with its version and hashes.
Installs use the lock, so a new release can't get in without a pull request.

To change a package, edit the `.in` file, then rebuild its lock from the same
folder. This needs Python 3.14 and `pip-tools` in a throwaway venv:

```bash
PIP_UPLOADED_PRIOR_TO=P7D pip-compile --generate-hashes --strip-extras \
  --output-file=requirements.txt requirements.in
```

`P7D` skips releases from the last 7 days, the same wait as Dependabot.

## Container images

Four images are [Docker Hardened Images](https://docs.docker.com/dhi/) (DHI):
free rebuilds by Docker with fewer packages, so fewer vulnerabilities. Pull the
rest only from the official vendor. The Compose files and Dockerfiles
pin each image by tag and digest. Use these pages to find new releases and
tags.

| Image | Used by | Releases | Tags |
| --- | --- | --- | --- |
| `dhi.io/cloudflared` | `dsv-tunnel` | [cloudflared releases](https://github.com/cloudflare/cloudflared/releases) | [DHI cloudflared](https://hub.docker.com/hardened-images/catalog/dhi/cloudflared) |
| `dhi.io/nginx` | `dsv-nginx` | [nginx downloads](https://nginx.org/en/download.html) | [DHI nginx](https://hub.docker.com/hardened-images/catalog/dhi/nginx) |
| `dhi.io/postgres` | `dsv-db` | [PostgreSQL versioning policy](https://www.postgresql.org/support/versioning/), [PostgreSQL end of life](https://endoflife.date/postgresql) | [DHI postgres](https://hub.docker.com/hardened-images/catalog/dhi/postgres) |
| `dhi.io/grafana` | `dsv-analytics` | [Grafana releases](https://github.com/grafana/grafana/releases) | [DHI grafana](https://hub.docker.com/hardened-images/catalog/dhi/grafana) |
| `python` | `dsv-app` and `dsv-pipeline` (base) | [Python downloads](https://www.python.org/downloads/) | [python tags](https://hub.docker.com/_/python/tags) |

`curlimages/curl` isn't part of the stack. `infra/az/init-setup-vm.sh` uses
it once, unpinned, to query the VM's metadata service, so Dependabot doesn't
track it.

### Docker Hardened Images login

`dhi.io` refuses anonymous pulls. It needs a free Docker account and a
read-only [access token](https://app.docker.com/settings/personal-access-tokens),
set in each place that pulls:

- Workstation: `docker login dhi.io`, once.
- GitHub: `DHI_USERNAME` and `DHI_TOKEN`, as Actions secrets and again as
  Dependabot secrets.
- VMs: `dsv-dhi-username` and `dsv-dhi-token` in the env's Key Vault.
  - Put `DHI_USERNAME` and `DHI_TOKEN` in `~/.config/dsv/<env>.env` (template:
    `infra/scripts/dsv.env-example`).
  - `infra/scripts/dsv-put-dhi-login.sh` writes them to the vault;
    `make dsv-infra` runs it.
  - `deploy.sh` logs in for the pull, then logs out. The login never goes in
    `.env`, so it doesn't stay on the VM's disk or in its snapshots.

Good to know:

- Trivy doesn't know the OS of the DHI `nginx` and `postgres` images yet, so it
  skips their packages and reports 0 findings. `rescan-images.yml` scans every
  DHI image with [Grype](https://github.com/anchore/grype) instead.
  - Trivy's fix is open: [aquasecurity/trivy#11027](https://github.com/aquasecurity/trivy/pull/11027).
- The images run as non-root users, and Grafana and cloudflared have no shell.
  `docker compose exec dsv-analytics sh` doesn't work.

## Base operating systems

Most images use the same Alpine release, so an Alpine end of life affects
several services at once. Check the base when you bump an image.

- Alpine 3.24: `python`, `dhi.io/postgres`, and `dhi.io/nginx`. See
  [Alpine releases](https://alpinelinux.org/releases/).
- Debian 13 (distroless): `dhi.io/cloudflared` and `dhi.io/grafana`. See
  [Debian releases](https://www.debian.org/releases/).

## Update rules

Dependabot opens one grouped pull request per ecosystem each week and waits 7
days after a release. Security updates skip the wait. It ignores these updates,
so you must make them by hand:

- Python major and minor versions
- PostgreSQL, Grafana, and nginx major versions
- nginx minor versions, because the next minor version is mainline. Move to
  the next stable branch (the next even minor version) by hand.
- Terraform provider major versions

## Secrets in Terraform and config files

Terraform state, variable, and plan files can hold secret values. Don't commit
them. Two layers enforce this:

- `.gitignore` excludes `*.tfstate*`, `terraform.tfvars`, `*.secret.tfvars`,
  `*.auto.tfvars`, `*.tfplan`, crash logs, and override files. The
  `infra/archived/terraform/envs/<env>/*.tfvars` files hold only non-secret settings, so
  they're committed along with `*.tfvars.example` files.
- The pre-commit hooks run gitleaks, `detect-private-key`, and a local hook
  that blocks those file types even when someone force-adds them. Put secret
  values in a `<layer>.secret.tfvars` file, never in a committed `.tfvars`.

Mark every Terraform variable that holds a secret with `sensitive = true`.
