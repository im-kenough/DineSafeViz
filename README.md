# DineSafeViz

DineSafeViz turns Toronto Public Health's food inspection data into searchable restaurant histories and an interactive dashboard. See it live at [dinesafeviz.com](https://dinesafeviz.com).

The data comes from [DineSafe](https://open.toronto.ca/dataset/dinesafe/) on the City of Toronto's Open Data portal.

## What it does

### Search

Find a restaurant by name or address, and see every inspection and infraction.

![Searching for a restaurant, zooming in on the map and opening its inspection history](docs/img/root-readme/search.gif)

### Analytics dashboard

Explore **over 26 years** of inspection statistics.

![Opening the dashboard and loading the last 15 years of inspections](docs/img/root-readme/dashboard.gif)

### Inspections by day

See which restaurants were inspected each day, and their results.

![Browsing the latest inspections, opening one restaurant, then jumping to a quarter in 2023](docs/img/root-readme/inspections.gif)

## How the app works

A Docker Compose stack on one Azure VM. Visitors arrive through Cloudflare Tunnel, so the VM has no open web ports.

```mermaid
flowchart LR
    visitor([Visitor]) --> cf[Cloudflare]
    cf --> nginx[nginx<br/>reverse proxy]
    nginx -- "/" --> app[Flask app<br/>web pages]
    nginx -- "/analytics/" --> grafana["Inspections dashboard<br/>(Grafana)"]
    app --> db[(Postgres)]
    grafana --> db
    tod[Toronto Open Data] --> pipeline[Data pipeline<br/>weekday mornings]
    pipeline <--> blob[(Azure Blob<br/>raw zone)]
    pipeline --> db
```

| Layer | Technology |
| --- | --- |
| Web app | Python, Flask, Gunicorn |
| Database | PostgreSQL |
| Analytics | Grafana |
| Reverse proxy | nginx |
| Containers | Docker, Docker Compose |
| Infrastructure | Azure, Cloudflare, Terraform, Ansible |
| CI/CD | GitHub Actions |

More: [App architecture](docs/ref/2-app-architecture.md), [Data architecture](docs/ref/3-1-data-architecture.md)

## Infrastructure

Each environment has its own Azure subscription, and is built from the same Terraform and Ansible code. `prod01` runs all the time. `stg01` is shut down most nights to save money.

```mermaid
flowchart TB
    visitor(["Visitor"]) --> tunnel["Cloudflare<br/>DNS and tunnel"]
    operator(["Operator"])
    actions["GitHub Actions"]

    subgraph rg["Azure resource group"]
        subgraph net["Virtual network, behind a firewall"]
            vm["Ubuntu VM<br/>Docker Compose stack"]
        end
        kv[("Key Vault<br/>secrets")]
        st[("Storage<br/>raw CSVs")]
        mc["Update Manager<br/>weekly OS patches"]
    end

    tunnel <-. "tunnel, opened<br/>by the VM" .-> vm
    operator -->|"SSH, home IP only"| vm
    actions -->|"Run Command,<br/>no stored keys"| vm
    vm -->|"managed identity"| kv
    vm -->|"managed identity"| st
    mc --> vm
```

More: [Azure resources](docs/ref/6-azure-resources.md), [Build an environment](docs/how-to/iac/build-an-environment.md)

## Delivery

Every merge to `main` goes to stg by itself. Prod needs an approval.

```mermaid
flowchart LR
    pr["<b>Pull request</b><br/>lint, tests,<br/>security scans"] --> merge["<b>Merge</b><br/>build, scan and<br/>sign images"]
    merge --> stg["<b>stg01</b><br/>automatic<br/>deploy"]
    stg --> tag["<b>Promote</b><br/>tag vX.Y.Z,<br/>CI runs again"]
    tag --> approve{"<b>Approve</b>"}
    approve --> prod["<b>prod01</b><br/>verify, snapshot,<br/>deploy"]
```

- **Security at every stage:** secret scanning, SAST, dependency, image and infrastructure scans, signed images with an SBOM, and weekly rescans. All with free tools.
- **Dependencies:** pinned by hash or digest, and updated by Dependabot.

More: [About the delivery pipeline](docs/explanations/delivery-pipeline.md), [Continuous integration](docs/ref/4-ci.md), [Security controls](docs/ref/5-devsecops.md), [Testing](docs/ref/9-testing.md)

## AI

DineSafeViz is built with Claude Code and a [software factory](docs/ref/8-software-factory.md) that turns GitHub issues into tested, reviewed pull requests. Claude also reviews pull requests, labels them and summarizes releases.

More: [About AI use and its guardrails](docs/explanations/ai-usage-and-guardrails.md)

## Repository structure

| Folder | Holds |
| --- | --- |
| `src/dsv-app` | Flask web app |
| `src/dsv-pipeline` | Data pipeline |
| `src/dsv-db` | Database schema, migrations and roles |
| `src/dsv-nginx` | Reverse proxy config |
| `src/dsv-analytics` | Grafana dashboard and data source |
| `infra/` | Terraform and Ansible |
| `deploy/` | Settings templates and systemd units |
| `scripts/` | Deploy, pipeline and test scripts |
| `tests/` | Repo tests and browser tests |
| `docs/` | [All the documentation](docs/README.md) |
