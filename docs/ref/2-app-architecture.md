# App architecture

How DineSafeViz works and what it runs on.

## Overview

DineSafeViz shows the City of Toronto's DineSafe restaurant inspections.

- Runs as a Docker Compose stack on an Azure VM.
- Cloudflare Tunnel brings visitors in. The VM publishes no ports.
- nginx routes `/analytics/` to the inspections dashboard (Grafana) and
  everything else to the Flask app.
- nginx adds security headers (HSTS, CSP, X-Frame-Options and others) to
  every response. The Flask pages get a strict CSP with no inline scripts;
  Grafana gets no CSP. See `src/dsv-nginx/nginx.conf`.
- The Flask app and the inspections dashboard (Grafana) read the same Postgres
  database. The dashboard shows statistics about the dataset, not monitoring.
- A data pipeline, on a weekday timer or on demand, loads the data:
  Toronto Open Data → Azure Blob raw zone → Postgres.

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

## Flask app

The Flask app is `src/dsv-app/app.py`. Gunicorn runs it with 1 worker and 4
threads on port 8000.

| Route                 | Returns                                                                                                                                     |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| `/`                   | Home page with total inspections and years of data.                                                                                         |
| `/inspections`        | One quarter (`?year=&q=`), grouped by day and establishment.                                                                                |
| `/inspections/month`  | One month as an HTML fragment, loaded when you expand an older month.                                                                       |
| `/establishment/<id>` | Every inspection for one establishment ID, newest first. 404 for a malformed or unknown ID.                                                 |
| `/search`             | Restaurants whose name or address contains every word of `?q=` (3+ characters each), 50 per page, under a map of every match (up to 1,000). |
| `/dashboard`          | The inspections dashboard (Grafana) in an iframe (`/analytics/d/dinesafe/dinesafe-inspections?kiosk`).                                      |
| `/info`               | What the severities and results mean.                                                                                                       |
| `/healthz`            | Liveness.                                                                                                                                   |
| `/readyz`             | Readiness. Checks the database connection.                                                                                                  |

For how search finds restaurants, see [Restaurant search](3-11-search.md).

The search and restaurant pages draw maps with Leaflet, vendored in
`src/dsv-app/static/vendor/leaflet/` (see `SOURCE.md` there for the pinned
version and checksums), so the site loads no third-party script. Visitors'
browsers fetch the map tiles from `tile.openstreetmap.org`; the server makes
no outbound requests for maps.

## Access

Each service connects to Postgres with its own role. The inspections dashboard
(Grafana) has separate paths for visitors and admins.

| Who                        | Connects to                     | As                  | Access                                                     |
| -------------------------- | ------------------------------- | ------------------- | ---------------------------------------------------------- |
| `dsv-app`, `dsv-analytics` | Postgres                        | `dinesafe_app`      | `SELECT` only. 10-second `statement_timeout`.              |
| `dsv-pipeline`             | Postgres                        | `dinesafe_migrator` | Writes `inspections` and `load_log`.                       |
| Visitors                   | Inspections dashboard (Grafana) | Anonymous viewer    | Through nginx, read-only, except short links from the Share button. See [the public rules](#rules-for-public-requests). |
| Admins                     | Inspections dashboard (Grafana) | Admin               | SSH tunnel to `172.30.10.30:3000`. On the VMs a session lasts 1 day at most, or 1 hour unused. |

### Rules for public requests

- Everywhere (`src/dsv-nginx/nginx.conf`):
  - Rate limits per visitor: 2 searches and 5 dashboard queries a second, with
    room for bursts. Over that, nginx answers 429.
  - One IPv6 network (/64) counts as one visitor.
  - A visitor gets no answer to a dashboard query after 30 seconds. Most queries
    stop then too. See [Roles and grants](3-3-database.md#roles-and-grants).
- On the VMs only (`src/dsv-nginx/snippets/vm-public.conf`):
  - 404: Grafana's sign-in, password reset and metrics pages, its data source
    and alert rule testers, and its old short-link route.
  - 404, never cached: requests with a sign-in header or a Grafana session
    cookie. Only admins have those, and they use the tunnel.
  - 403: writes to Grafana's `/apis/` routes, except the two the dashboard page
    needs (feature flags and the Share button).
  - Each short link from the Share button is stored, so a visitor can make 10 at
    once, then 6 a minute.

## Compose services

The diagram shows the stack on the VM: `docker-compose.yml` merged with
`docker-compose.vm.yml`. The labels on the arrows are the target ports. Image
labels show version lines; for the standards, see
[Dependencies](20-dependencies.md).

```mermaid
flowchart LR
    cf([Cloudflare]) <-. "outbound tunnel" .-> tunnel

    subgraph edge["edge network"]
        tunnel["dsv-tunnel<br/>dhi.io/cloudflared:2026.x<br/>metrics :2000"]
    end

    nginx["dsv-nginx<br/>dhi.io/nginx:1.30.x-alpine3.24<br/>:80"]

    subgraph backend["backend network: internal, 172.30.10.0/24"]
        app["dsv-app<br/>ghcr.io/im-kenough/dsv-app<br/>:8000"]
        analytics["dsv-analytics<br/>Inspections dashboard (Grafana)<br/>dhi.io/grafana:13.x<br/>172.30.10.30:3000"]
        db[("dsv-db<br/>dhi.io/postgres:18.x-alpine3.24<br/>:5432")]
    end

    pipeline["dsv-pipeline<br/>ghcr.io/im-kenough/dsv-pipeline<br/>profile: pipeline"]

    subgraph egress["egress network"]
        internet((Internet))
    end

    dbvol[/"volume<br/>dsv-db-data"/]
    gvol[/"volume<br/>dsv-grafana-data"/]

    tunnel -- ":80" --> nginx
    nginx -- ":8000" --> app
    nginx -- ":3000" --> analytics
    app -- ":5432" --> db
    analytics -- ":5432" --> db
    pipeline -- ":5432" --> db
    pipeline --> internet
    db --- dbvol
    analytics --- gvol
```

| Service         | Networks (VM)       | Memory (VM) | Notes                                        |
| --------------- | ------------------- | ----------- | -------------------------------------------- |
| `dsv-tunnel`    | `edge`              | 64 MiB      | VM only. Token from `TUNNEL_TOKEN`.          |
| `dsv-nginx`     | `edge`, `backend`   | 64 MiB      | Re-resolves container names every 5 seconds. |
| `dsv-app`       | `backend`           | 192 MiB     | Runs as `nonroot`.                           |
| `dsv-db`        | `backend`           | 320 MiB     | Data in the `dsv-db-data` volume.            |
| `dsv-analytics` | `backend`           | 320 MiB     | Fixed IP for the admin SSH tunnel.           |
| `dsv-pipeline`  | `egress`, `backend` | 256 MiB     | `ingest`, `load`, or `run`. One-shot.        |

- Locally:
  - Compose builds `dsv-app` and `dsv-pipeline` from `src/dsv-app` and
    `src/dsv-pipeline`.
  - All services share the default network.
  - nginx is published on `8080` and the inspections dashboard (Grafana) on
    `3000`.
- On the VMs:
  - Both app images come from GHCR, tagged with `DSV_VERSION` from
    `scripts/deploy.sh`.
  - `ports: !reset []` removes every published port.
- Startup order:
  - `dsv-db` → `dsv-app` and `dsv-analytics` → `dsv-nginx` → `dsv-tunnel`.
  - Only `dsv-db` and `dsv-app` are waited on until healthy. The Grafana image
    can't check itself, so `dsv-nginx`'s health check asks Grafana.
- `dsv-pipeline`:
  - Its `pipeline` profile keeps `docker compose up` from starting it.
  - Only `scripts/pipeline.sh` runs it.

## Networks and hardening

The VM override splits the services across three networks and hardens every
container.

- `edge`: cloudflared's outbound connection, and its link to nginx.
- `backend`: internal. No route to the internet or the Azure instance metadata
  service.
- `egress`: lets `dsv-pipeline` reach Toronto Open Data and the storage
  account.
- `dsv-nginx` and `dsv-pipeline` are the only paths between `backend` and the
  outside.
- Every service:
  - sets `no-new-privileges`
  - rotates its logs (3 files of 10 MB each)
  - has a memory limit
- Every service drops all Linux capabilities and runs as a non-root user.
- Every service runs with a read-only root filesystem and a `/tmp` tmpfs.
  `dsv-nginx` also has a volume for its page buffers, `dsv-nginx-temp`.
