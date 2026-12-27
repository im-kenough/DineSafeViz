# App architecture

The parts of the running app: containers, routes, networks and access. For the Azure side, see [Azure resources](6-azure-resources.md).

DineSafeViz is a Docker Compose stack on one Azure VM. The VM publishes no web ports: visitors arrive through Cloudflare Tunnel.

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

The Grafana dashboard shows statistics about the inspections. It isn't used to monitor the site.

## Services

| Service | Image | Port | Memory limit | Job |
| --- | --- | --- | --- | --- |
| `dsv-tunnel` | `dhi.io/cloudflared` | n/a | 64 MiB | Connects out to Cloudflare. VMs only |
| `dsv-nginx` | `dhi.io/nginx` | 80 | 64 MiB | Routes requests, sets security headers and rate limits |
| `dsv-app` | `ghcr.io/im-kenough/dsv-app` | 8000 | 192 MiB | Web pages: Flask on Gunicorn, 1 worker with 4 threads |
| `dsv-analytics` | `dhi.io/grafana` | 3000 | 320 MiB | Inspections dashboard |
| `dsv-db` | `dhi.io/postgres` | 5432 | 320 MiB | Inspection data, in the `dsv-db-data` volume |
| `dsv-pipeline` | `ghcr.io/im-kenough/dsv-pipeline` | n/a | 256 MiB | Loads the data, then exits. Only `scripts/pipeline.sh` starts it |

- Memory limits apply on the VMs only.
- For versions, see [Dependencies](20-dependencies.md).
- Startup order: `dsv-db`, then `dsv-app` and `dsv-analytics`, then `dsv-nginx`, then `dsv-tunnel`.

## Web routes

`src/dsv-app/app.py` serves these:

| Route | Returns |
| --- | --- |
| `/` | Home page, with total inspections and years of data |
| `/inspections` | One quarter (`?year=&q=`), by day and restaurant |
| `/inspections/month` | One month as an HTML fragment, loaded when you expand it |
| `/search` | Restaurants that match `?q=`, with a map. See [Restaurant search](3-11-search.md) |
| `/establishment/<id>` | One restaurant's inspections, newest first. 404 for an unknown ID |
| `/dashboard` | The Grafana dashboard, in a frame |
| `/info` | What the severities and results mean |
| `/healthz` | `ok` while the app runs |
| `/readyz` | `ok` while the app can reach the database, otherwise 503 |

Maps use Leaflet, which is stored in the repo, so the site loads no library from elsewhere. The visitor's browser gets the map tiles from OpenStreetMap.

## Networks on the VMs

```mermaid
flowchart LR
    cf([Cloudflare]) <-. "outbound tunnel" .-> tunnel

    subgraph edge["edge"]
        tunnel["dsv-tunnel"]
    end

    nginx["dsv-nginx<br/>:80"]

    subgraph backend["backend: internal, no internet"]
        app["dsv-app<br/>:8000"]
        analytics["dsv-analytics<br/>172.30.10.30:3000"]
        db[("dsv-db<br/>:5432")]
    end

    pipeline["dsv-pipeline"]

    subgraph egress["egress"]
        internet((Toronto Open Data<br/>Azure Storage))
    end

    tunnel --> nginx
    nginx --> app
    nginx --> analytics
    app --> db
    analytics --> db
    pipeline --> db
    pipeline --> internet
```

| Network | Services | Reaches the internet |
| --- | --- | --- |
| `edge` | `dsv-tunnel`, `dsv-nginx` | Yes |
| `backend` (172.30.10.0/24) | `dsv-nginx`, `dsv-app`, `dsv-analytics`, `dsv-db`, `dsv-pipeline` | No |
| `egress` | `dsv-pipeline` | Yes |

No container can reach Azure's instance metadata service, so none can get the VM's Azure tokens. `dsv-imds-block.service` blocks it on the host.

### Container hardening

Every container on a VM:

- runs as a non-root user, with no Linux capabilities and no way to gain more
- has a read-only file system, except its data volumes and `/tmp`
- has a memory limit, and keeps at most 3 log files of 10 MB

## Access to the data

| Who | Reaches | As | Can |
| --- | --- | --- | --- |
| `dsv-app` | Postgres | `dinesafe_app` | Read. Queries stop after 10 seconds |
| `dsv-analytics` | Postgres | `dinesafe_grafana` | Read. Queries stop after 10 seconds, 10 connections at most |
| `dsv-pipeline` | Postgres | `dinesafe_migrator` | Read, insert and delete |
| Visitors | Grafana | Anonymous viewer | View, through nginx |
| Admins | Grafana | Admin | Edit, through an SSH tunnel |

For the exact rights, see [Roles and grants](3-3-database.md#roles-and-grants).

To open Grafana as an admin on a VM, start the tunnel, then go to `http://localhost:3000/analytics/`:

```bash
ssh -L 3000:172.30.10.30:3000 <vm>
```

A session lasts 1 day at most, or 1 hour unused.

## Rules for public requests

Everywhere, from `src/dsv-nginx/nginx.conf`:

| Rule | Limit |
| --- | --- |
| Searches, per visitor | 2 a second, with a burst of 10. Then 429 |
| Inspections pages and their months, per visitor | 1 a second, with a burst of 20. Then 429 |
| Dashboard queries, per visitor | 5 a second, with a burst of 80. Then 429 |
| Wait for a dashboard answer | 30 seconds |
| Security headers | HSTS, `X-Frame-Options`, `X-Content-Type-Options` and others on every response |
| Content Security Policy | On every page except Grafana's. No inline scripts |
| Compression | gzip for pages, CSS, JavaScript, JSON and SVG |

An IPv6 /64 network counts as one visitor.

Browser caching of static files, set by `dsv-app`:

- Browsers keep them for 1 year. Cloudflare can too
- Pages link them with `?v=<file time in hex>`, so a changed file gets a new URL
- Only a URL with the file's current `?v=` is cached. Otherwise someone could request the next release's URL early, and Cloudflare would keep the old file under it
- Fonts and web manifest icons have no `?v=`, so browsers check for a newer one each time

On the VMs only, from `src/dsv-nginx/snippets/vm-public.conf`:

| Request | Answer |
| --- | --- |
| Grafana's sign-in, password, metrics, data source and alert rule pages | 404 |
| Any request with a sign-in header or a Grafana session cookie | 404, never cached |
| Writes to Grafana's `/apis/` | 403, except for the two that the dashboard page needs |
| Short links from the Share button, per visitor | 6 a minute, with a burst of 10. Then 429 |

## Differences on your machine

| | Local (`dev`) | VM |
| --- | --- | --- |
| Compose files | `docker-compose.yml` | Also `docker-compose.vm.yml` |
| App images | Built from `src/` | Pulled from GHCR, by digest |
| Site | `http://localhost:8080` | Cloudflare Tunnel |
| Grafana | `http://localhost:3000`, sign-in works | SSH tunnel only |
| Networks | One, with internet access | Three, as above |
| Memory limits and hardening | No | Yes |
