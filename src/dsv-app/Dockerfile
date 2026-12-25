# Image for dsv-app: the Flask app, served by Gunicorn as a non-root user.

FROM python:3.14.11-alpine3.24@sha256:648478d95d4e8bc6962522ad90027fbef3ffce2cfe17f964138dfab8f2c5b6c7

# Prints logs right away with no buffering so docker logs sees them
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

# Security remediation: update the Alpine system packages, since the pinned
# base image carried HIGH CVEs (busybox, ssl_client, sqlite-libs) in image scans.
RUN apk upgrade --no-cache

# Create a nonroot user and group with a fixed UID/GID, so the app doesn't run as root
RUN addgroup -S -g 65532 nonroot \
 && adduser -S -D -H -u 65532 -G nonroot nonroot

# Install dependencies for building Python packages and for running the app
# If only app.py changes, but not requirements.txt, then docker will cache the requirements
WORKDIR /app
COPY requirements.txt .
# --require-hashes: install only the exact files that requirements.txt lists.
RUN pip install --no-cache-dir --require-hashes -r requirements.txt

# Security remediation: Uninstall pip since its bundled packages
# (urllib3, msgpack, setuptools) carried HIGH CVEs in image scans.
# Not used during runtime anyways.
RUN python -m pip uninstall -y pip

# Copy the code, excluding .dockerignore contents
COPY --chown=nonroot:nonroot . .

# Run the app as nonroot user
USER nonroot:nonroot

# docker-compose.yml sets the health check, which replaces this line.
HEALTHCHECK NONE

# default command to run the app
# start gunicorn with the config file and load the app module
CMD ["gunicorn", "-c", "gunicorn.conf.py", "app:app"]
