# Image for dsv-pipeline: the data pipeline (Toronto Open Data -> Blob raw
# zone -> Postgres) that scripts/pipeline.sh runs.

FROM python:3.14.11-alpine3.24@sha256:648478d95d4e8bc6962522ad90027fbef3ffce2cfe17f964138dfab8f2c5b6c7
# PYTHONDONTWRITEBYTECODE keeps the .pyc files pip writes for itself and the
# stdlib out of the image. PYTHONUNBUFFERED prints each progress line at once,
# so the journal keeps them even when systemd kills a stuck run.
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

# Security remediation: update the Alpine system packages, since the pinned
# base image carried HIGH CVEs (busybox, ssl_client, sqlite-libs) in image scans.
RUN apk upgrade --no-cache

RUN addgroup -S -g 65532 nonroot \
 && adduser -S -D -H -u 65532 -G nonroot nonroot

WORKDIR /app

COPY requirements.txt .
# --require-hashes: install only the exact files that requirements.txt lists.
RUN pip install --no-cache-dir --require-hashes -r requirements.txt

# Security remediation: Uninstall pip since its bundled packages
# (urllib3, msgpack, setuptools) carried HIGH CVEs in image scans.
# Not used during runtime anyways.
RUN python -m pip uninstall -y pip

COPY --chown=nonroot:nonroot dinesafe_csv.py loader.py data.py pipeline.py ./

USER nonroot:nonroot

# Runs once and exits, so there's nothing to health check.
HEALTHCHECK NONE

# Entrypoint is the script that runs the pipeline, and it takes a subcommand as an argument.
# scripts/pipeline.sh passes the subcommand: ingest, load, or run.
ENTRYPOINT ["python3", "pipeline.py"]
CMD ["--help"]
