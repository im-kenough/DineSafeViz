# DineSafeViz

## 1. Introduction

DineSafeViz is a containerized web app that builds inspection reports and
interactive analytics from Toronto Public Health's food safety data.

The app retrieves and parses the DineSafe dataset (Toronto Public Health's food
safety program) from the City of Toronto's Open Data Portal.

![DineSafeViz home page](docs/archived/docs/img/root-readme/dsv-home-1.png)

## 2. Features

### 2.1 Search

<!-- TODO: replace with GIF -->

Type in a restaurant name to see its inspection record and any health code
violations.

![Inspection results page](docs/archived/docs/img/root-readme/dsv-inspect-1.png)

### 2.2 Analytics dashboard

<!-- TODO: replace with GIF -->

Explore and get a statistical breakdown of **over 26 years** of inspection data.

![DineSafeViz analytics dashboard](docs/archived/docs/img/root-readme/dsv-dash-1.png)

### 2.3 Inspections data

<!-- TODO: replace with GIF -->

See a daily breakdown of which establishments were inspected and their results.

## 3. Application architecture

- Runs as a Docker Compose stack on an Azure VM.
- Cloudflare Tunnel brings visitors in. The VM publishes no ports.
- nginx routes `/analytics/` to the inspections dashboard (Grafana) and
  everything else to the Flask app.
- A data pipeline loads the data on a weekday timer:
  Toronto Open Data → Azure Blob raw zone → Postgres.
- Details: [App architecture](docs/ref/2-app-architecture.md)

```mermaid
flowchart LR
    visitor([Visitor]) --> cf[Cloudflare]
    cf --> nginx[nginx<br/>reverse proxy]
    nginx -- "/" --> app[Flask app<br/>web pages]
    nginx -- "/analytics/" --> grafana["Inspections dashboard<br/>(Grafana)"]
    app --> db[(Postgres)]
    grafana --> db
    tod[Toronto Open Data] --> pipeline[Data pipeline]
    pipeline <--> blob[(Azure Blob<br/>raw zone)]
    pipeline --> db
```

Technology stack

| Layer          | Technology                               |
| -------------- | ---------------------------------------- |
| Web app        | Python, Flask, Gunicorn                  |
| Database       | PostgreSQL                               |
| Analytics      | Grafana                                  |
| Reverse proxy  | nginx                                    |
| Containers     | Docker, Docker Compose                   |

## 4. Infrastructure

- Hosted on Azure, one subscription per environment (prod, stg)
  - Prod runs 24/7 on the Azure free-account VM and disk allowances
  - Stg VMs run only while testing and are deallocated nightly
- Each environment holds:
  - Compute: Ubuntu VM with a managed identity, patched weekly by Update Manager
  - Network: virtual network and subnet firewall (NSG), no inbound web ports
  - Secrets: Key Vault, reachable only from the VM subnet
  - Storage: private Blob container for the raw DineSafe CSVs
  - Cost: monthly budget with spend alerts
- Ingress: Cloudflare Tunnel serves `dinesafeviz.com`
- Built with Terraform and Ansible: [Build an environment](docs/how-to/iac/build-an-environment.md)
- Details: [Azure resources](docs/ref/6-azure-resources.md)

## 5. Automation

### 5.1 CI - Continuous Integration

- Every pull request is linted, tested and security-checked before it merges
- Owned images are built and scanned on every pull request, then published to
  GitHub Container Registry (GHCR) on merge
- Published and upstream images are rescanned weekly for new vulnerabilities
- Dependabot keeps dependencies current; Release Drafter writes release notes
- Details: [Continuous integration](docs/ref/4-ci.md),
  [DevSecOps](docs/ref/5-devsecops.md)

### 5.2 CD - Continuous Delivery

- `scripts/deploy.sh` pulls a published image tag onto a VM
- Stg: every push to `main` deploys to the stg VM through Azure Run Command
  (no SSH, no open ports): [Continuous delivery to stg](docs/how-to/deploy/continuous-delivery-stg.md)
- Prod: an operator runs the deploy by hand: [Deploy to prod](docs/how-to/deploy/deploy-prod.md)

## 6. AI

Built using Claude Code, leveraging skills, workflows and a
[software factory](docs/ref/8-software-factory.md).

Integrated Claude into GitHub Actions to perform:
- code review: `.github/workflows/claude-code-review.yml`
- security review: `.github/workflows/claude-security-review.yml`
- pull request labeling: `.github/workflows/claude-labeler.yml`

## 7. Repository structure

| Folder              | What it holds                                              |
| ------------------- | ---------------------------------------------------------- |
| `src/`              | Application source, one folder per container               |
| `src/dsv-app`       | Flask web app                                              |
| `src/dsv-pipeline`  | Data pipeline that loads the DineSafe CSVs                 |
| `src/dsv-db`        | PostgreSQL schema, migrations and roles                    |
| `src/dsv-nginx`     | nginx reverse proxy config                                 |
| `src/dsv-analytics` | Grafana dashboards and data sources                        |
| `docs/`             | Reference pages, how-to guides and design decisions        |
| `infra/`            | Terraform and Ansible infrastructure code                  |
| `deploy/`           | Per-environment settings templates and systemd units       |
| `scripts/`          | Deploy, pipeline, secrets and local CI scripts             |
| `tests/`            | Repo-level tests and browser (e2e) tests                   |
| `.github/`          | GitHub Actions workflows and Dependabot config             |
