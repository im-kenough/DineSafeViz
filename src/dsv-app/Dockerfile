# Image for dsv-app: the Flask app, served by Gunicorn as a non-root user.

FROM python:3.14.10-alpine3.24@sha256:5862d971d1f0ae26b258cefa4e893556b1d3aba81bd2ff30888704ad378bab67

# Prints logs right away with no buffering so docker logs sees them
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

# Create a nonroot user and group with a fixed UID/GID, so the app doesn't run as root
RUN addgroup -S -g 65532 nonroot \
 && adduser -S -D -H -u 65532 -G nonroot nonroot

# Install dependencies for building Python packages and for running the app
# If only app.py changes, but not requirements.txt, then docker will cache the requirements
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Security remediation: Uninstall pip since its bundled packages
# (urllib3, msgpack, setuptools) carried HIGH CVEs in image scans.
# Not used during runtime anyways.
RUN python -m pip uninstall -y pip

# Copy the code, excluding .dockerignore contents
COPY --chown=nonroot:nonroot . .

# Run the app as nonroot user
USER nonroot:nonroot

# default command to run the app
# start gunicorn with the config file and load the app module
CMD ["gunicorn", "-c", "gunicorn.conf.py", "app:app"]
