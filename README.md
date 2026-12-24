# DineSafeViz

## 1. Introduction

DineSafeViz is a containerized web app that builds inspection reports and
interactive analytics from Toronto Public Health's food safety data.

The app retrieves and parses the DineSafe dataset (Toronto Public Health's food
safety program) from the City of Toronto's Open Data Portal.

![DineSafeViz home page](docs/archived/docs/img/root-readme/dsv-home-1.png)

## 2. Features

### 2.1 Search

Type in a restaurant name to see its inspection record and any health code
violations.

![Searching for a restaurant, zooming in on the map and opening its inspection history](docs/img/root-readme/search.gif)

### 2.2 Analytics dashboard

Explore and get a statistical breakdown of **over 26 years** of inspection data.

![Opening the dashboard and loading the last 15 years of inspections](docs/img/root-readme/dashboard.gif)

### 2.3 Inspections data

See a daily breakdown of which establishments were inspected and their results.

![Browsing the latest inspections, opening one restaurant, then jumping to a quarter in 2023](docs/img/root-readme/inspections.gif)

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

stg01 is built and deployed by the infrastructure code. Prod moves to the same
pattern next.

```mermaid
flowchart TB
    visitor(["Visitor"])
    sysadmin(["Operator/SysAdmin"])
    actions["GitHub Actions"]

    subgraph cloudflare["Cloudflare"]
        tunnel["DNS + Tunnel"]
    end

    subgraph rg["Azure resource group: rg-dsv-stg01-cac-001"]
        mc["Maintenance configuration<br/>OS patching"]
        subgraph vnet["VNet"]
            subgraph snet["Subnet"]
                nsg["NSG<br/>subnet firewall:<br/>SSH from home IP"]
                vm["VM<br/>vm-dsv-stg01-cac-001<br/>Ubuntu + Docker"]
            end
        end
        kv["Key Vault<br/>secrets<br/>firewall:<br/>subnet + home IP"]
        st[("Storage account<br/>raw CSVs<br/>firewall:<br/>subnet + home IP")]
    end

    ghcr[("GHCR<br/>images")]
    tod["Toronto Open Data"]

    visitor --> tunnel
    tunnel -.->|"tunnel<br/>(VM dials out)"| vm
    sysadmin -->|"SSH"| nsg
    nsg --> vm
    actions -->|"OIDC login:<br/>start, stop, Run Command"| vm
    mc -->|"patch"| vm
    vm -->|"managed identity"| kv
    vm -->|"managed identity"| st
    vm -->|"pull"| ghcr
    vm -->|"new data"| tod
```

## 5. Automation

### 5.1 CI - Continuous Integration

- Workflow: [`.github/workflows/ci.yml`](.github/workflows/ci.yml)
- Every pull request is linted, tested and security-checked before it merges
- Owned images are built and scanned on every pull request, then published to
  GitHub Container Registry (GHCR) on merge
- Published and upstream images are rescanned weekly for new vulnerabilities
- Dependabot keeps dependencies current; Release Drafter writes release notes
- Details: [Continuous integration](docs/ref/4-ci.md),
  [DevSecOps](docs/ref/5-devsecops.md)

```mermaid
flowchart LR
    pr(["Open a PR"])
    merge(["Merge to main"])
    tag(["Push tag vX.Y.Z"])

    subgraph checks["Checks (ci.yml)"]
        direction TB
        lint["Lint + secret scan"]
        test["Tests (pytest)"]
        deps["Dependency review<br/>(PR only)"]
        scan["Build images +<br/>vulnerability scan"]
    end

    pr --> checks
    merge --> checks
    tag --> checks

    checks -->|"PR"| ready(["Ready to merge"])
    checks -->|"main or tag"| ghcr[("Publish images<br/>to GHCR")]
    ghcr -->|"tag only"| release["Publish<br/>GitHub release"]
```

### 5.2 CD - Continuous Delivery

- `scripts/deploy.sh` pulls a published image tag onto a VM
- Stg: every push to `main` deploys to the stg VM through Azure Run Command
  (no SSH, no open ports): [Continuous delivery to stg](docs/how-to/deploy/continuous-delivery-stg.md)
  - Runs as the `deploy-stg` job in [`.github/workflows/ci.yml`](.github/workflows/ci.yml), right after the images publish
- Prod: an operator runs the deploy by hand: [Deploy to prod](docs/how-to/deploy/deploy-prod.md)

```mermaid
flowchart LR
    subgraph prod["prod: manual"]
        direction LR
        p1(["CI published<br/>images for vX.Y.Z"]) --> p2["Snapshot<br/>the OS disk"]
        p2 --> p3["SSH in:<br/>deploy.sh prod vX.Y.Z"]
    end

    subgraph stg["stg: automatic, on every merge to main"]
        direction LR
        s1(["CI published<br/>images for main"]) --> s2["deploy-stg job<br/>logs in to Azure<br/>(OIDC)"]
        s2 --> s3{"VM on?"}
        s3 -->|"no"| s4(["Skip"])
        s3 -->|"yes"| s5["Run Command:<br/>deploy.sh stg main"]
    end

    subgraph deploy["deploy.sh on the VM"]
        direction TB
        d1["Check images<br/>are in GHCR"] --> d2["Write .env<br/>from Key Vault"]
        d2 --> d3["Pull images +<br/>start the stack"]
        d3 --> d4["Migrate DB +<br/>load data"]
        d4 --> d5["Smoke test"]
    end

    stg --> deploy
    prod --> deploy
```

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
