# Dependencies

The versions DineSafeViz standardizes on, and where its container images come from. Other docs and config comments link here instead of repeating versions.

To change a version, see [Update dependencies](../how-to/dependencies/update-dependencies.md).

## Version standards

| Dependency | Stay on | Why |
| --- | --- | --- |
| Python | 3.14.x | Same version in the images, CI and Ansible |
| PostgreSQL | 18.x | A new major version needs a data migration |
| nginx | 1.30.x | The stable branch. Odd minor versions, like 1.31, are mainline |
| Grafana | 13.x | A new major version can break dashboards |
| cloudflared | 2026.x | Calendar versions |
| Alpine | 3.24 | Base of the Python, PostgreSQL and nginx images |
| Debian | 13 | Base of the Grafana and cloudflared images |
| Terraform | 1.17.x | Pinned with the providers in each stack under `infra/terraform/dsv/` |

Everything else uses the latest stable or long-term support release. The files that pin each one:

| What | Pinned in |
| --- | --- |
| Python packages | `requirements*.in`, locked with hashes in the `.txt` file beside it |
| CI lint tools | `requirements-ci.in` |
| Ansible and its collections | `infra/ansible/requirements.in`, `infra/ansible/requirements.yml` |
| Terraform providers | `versions.tf` in each stack |
| Container images | Dockerfiles and `docker-compose*.yml`, by tag and digest |
| GitHub Actions | `.github/workflows/`, by commit SHA |
| Git hooks | `.pre-commit-config.yaml`, by commit SHA |

## Container images

Four images are [Docker Hardened Images](https://docs.docker.com/dhi/) (DHI). Docker rebuilds them for free, with fewer packages and so fewer vulnerabilities.

| Image | Used by | Releases | Tags |
| --- | --- | --- | --- |
| `dhi.io/cloudflared` | `dsv-tunnel` | [cloudflared releases](https://github.com/cloudflare/cloudflared/releases) | [DHI cloudflared](https://hub.docker.com/hardened-images/catalog/dhi/cloudflared) |
| `dhi.io/nginx` | `dsv-nginx` | [nginx downloads](https://nginx.org/en/download.html) | [DHI nginx](https://hub.docker.com/hardened-images/catalog/dhi/nginx) |
| `dhi.io/postgres` | `dsv-db` | [PostgreSQL versions](https://www.postgresql.org/support/versioning/) | [DHI postgres](https://hub.docker.com/hardened-images/catalog/dhi/postgres) |
| `dhi.io/grafana` | `dsv-analytics` | [Grafana releases](https://github.com/grafana/grafana/releases) | [DHI grafana](https://hub.docker.com/hardened-images/catalog/dhi/grafana) |
| `python` | Base of `dsv-app` and `dsv-pipeline` | [Python downloads](https://www.python.org/downloads/) | [python tags](https://hub.docker.com/_/python/tags) |

- The Grafana and cloudflared images have no shell, so `docker compose exec dsv-analytics sh` doesn't work.
- Trivy can't read the packages in the DHI nginx and PostgreSQL images yet, and reports 0 findings. `rescan-images.yml` scans every DHI image with [Grype](https://github.com/anchore/grype) as well. Trivy's fix is [in progress](https://github.com/aquasecurity/trivy/pull/11027).

### Docker Hardened Images login

`dhi.io` refuses anonymous pulls. Each place that pulls needs the username and a read-only token of a free Docker account:

| Place | Where the login is |
| --- | --- |
| Your workstation | `docker login dhi.io` |
| GitHub Actions | Actions secrets `DHI_USERNAME` and `DHI_TOKEN` |
| Dependabot | Dependabot secrets with the same names |
| VMs | Key Vault secrets `dsv-dhi-username` and `dsv-dhi-token` |

On a VM, `deploy.sh` logs in for the pull and then logs out, so the login doesn't stay on disk. To set it up, see [Set up the dhi.io login](../how-to/dependencies/update-dependencies.md#set-up-the-dhiio-login).

## What Dependabot updates

Dependabot opens grouped pull requests each week. It waits 7 days after a release, except for security updates. The rules are in `.github/dependabot.yml`.

- Python packages for the app, the pipeline and the CI tools
- Images in the Dockerfiles and Compose files
- Git hooks and GitHub Actions

### What Dependabot doesn't update

Update these by hand:

| What | Why |
| --- | --- |
| Python major and minor versions | Kept on 3.14 on purpose |
| PostgreSQL and Grafana major versions | Need a migration or a review |
| nginx major and minor versions | The next minor version is mainline. Move to the next even one |
| Terraform providers | Not set up for `infra/terraform/dsv/` yet |
| Ansible and its collections | Not set up |
| Browser test tools, `tests/e2e/requirements.in` | Not set up |
| hadolint and gitleaks images in `ci.yml`, ZAP image in `dast.yml` | Dependabot can't read them |
