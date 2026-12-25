#!/usr/bin/env bash
# Deploys DineSafeViz on its Azure VM, or on your workstation.
#
# Usage: scripts/deploy.sh stg|stgNN main
#        scripts/deploy.sh prod|prodNN vX.Y.Z
#        scripts/deploy.sh dev
#
# stg and prod: resolves the ref to a commit, confirms that commit's images
# are in GHCR, checks it out (and hands over to its deploy.sh if scripts/
# changed), writes .env from Key Vault, pulls and starts the stack, then runs
# the database migrations and loads the newest data from the Blob raw zone.
# Deploys never contact Toronto Open Data.
# dev: deploys the working tree as it is. Writes .env from deploy/dev.env,
# builds and starts the stack on http://localhost:8080, then migrates and
# loads from stg's raw zone (needs az login). Last, removes the old dsv
# images each rebuild leaves behind.
# Exits non-zero, with the failing services' logs printed last, if anything
# goes wrong: 3 if the data load failed on an empty database, else 1 (2 for
# bad usage). Everything runs inside main() so bash reads the whole script
# before the checkout can replace this file.
set -euo pipefail

usage() {
  echo "usage: deploy.sh stg|stgNN main | deploy.sh prod|prodNN vX.Y.Z | deploy.sh dev" >&2
  exit 2
}

source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

# Prints the stack's state, then the logs of every failed service plus any
# services named as arguments, and exits 1. With DSV_DEPLOY_LOGS=off (set by
# ci.yml, whose job log is public) it names the services but keeps their logs,
# which hold visitors' addresses and searches, on the VM.
fail() {
  error "FAILED. Current state:"
  docker compose ps -a >&2 || true
  local failed svc
  failed=$(docker compose ps -a --format json 2>/dev/null \
    | jq -r 'if type == "array" then .[] else . end
             | select(.Health == "unhealthy" or .State == "restarting"
                      or (.State == "exited" and .ExitCode != 0))
             | .Service' 2>/dev/null) || true
  for svc in $failed "$@"; do
    if [[ ${DSV_DEPLOY_LOGS:-on} == off ]]; then
      error "see the logs on the VM: docker compose logs --tail 50 $svc"
      continue
    fi
    echo "----- logs: $svc -----" >&2
    docker compose logs --no-color --tail 50 "$svc" >&2 || true
  done
  exit 1
}

# Checks out commit $1. If that changed scripts/, starts the deploy over with the
# checked-out deploy.sh, given main's arguments $2 and $3: each version's scripts
# only work with that version's files, so a rollback needs the old ones. The
# second run is already at $1, so it doesn't hand over again.
check_out() {
  local commit=$1 env_name=$2 ref=$3 before
  # v0.8.0 and older ignore DSV_DEPLOY_LOGS, and would print container logs into
  # the public job log.
  if [[ ${DSV_DEPLOY_LOGS:-on} == off ]] \
      && ! git grep -q DSV_DEPLOY_LOGS "$commit" -- scripts/deploy.sh; then
    die "$ref is too old for this workflow"
  fi
  before=$(git rev-parse HEAD)
  git checkout --quiet --detach "$commit" \
    || die "git checkout failed. Fix the working tree on the VM, then rerun."
  if [[ $before != "$commit" ]] && ! git diff --quiet "$before" "$commit" -- scripts; then
    info "handing over to the deploy.sh from $ref"
    exec scripts/deploy.sh "$env_name" "$ref"
  fi
}

# Pulls every image for environment $1, including the pipeline's, which is in a
# profile. dhi.io (Docker Hardened Images) refuses anonymous pulls, so this logs
# in first with the login from Key Vault. It never goes in .env, and the logout
# deletes it from ~/.docker, so it doesn't stay on the VM's disk. The trap logs
# out if the deploy is stopped before that (Ctrl-C, a dropped SSH session). The
# token goes in on stdin, which keeps it out of the process list.
pull_images() {
  local vault kv_token user token pulled=0
  vault=$(require_setting "deploy/$1.env" DSV_KEY_VAULT)
  kv_token=$(key_vault_token)
  user=$(key_vault_secret "$vault" dsv-dhi-username "$kv_token")
  token=$(key_vault_secret "$vault" dsv-dhi-token "$kv_token")
  trap 'docker logout dhi.io >/dev/null || true' EXIT
  printf '%s' "$token" | docker login dhi.io --username "$user" --password-stdin >/dev/null \
    || die "can't log in to dhi.io. Check dsv-dhi-username and dsv-dhi-token in the env's Key Vault."
  docker compose --profile pipeline pull --quiet || pulled=1
  docker logout dhi.io >/dev/null || warn "couldn't log out of dhi.io"
  trap - EXIT
  ((pulled == 0)) || die "couldn't pull the images. The running containers weren't changed."
}

# Starts the stack with `up $1` (--build or --no-build), waits for every
# service to be healthy, applies the migrations and database passwords, and
# smoke-tests nginx: /readyz checks that the app
# behind it can also query the database. dsv-pipeline, the only
# one-shot job, is in a profile, so `up --wait` never waits on it.
start_stack() {
  docker compose up -d "$1" --remove-orphans --wait --wait-timeout 600 || fail dsv-analytics
  # pipeline.sh does this too; doing it here first makes a failed migration
  # fail the deploy, not just the load.
  set_up_db || fail dsv-db
  # Compose doesn't recreate dsv-db when only pg_hba.conf changed, so make
  # Postgres read it again. Open connections stay open.
  db_psql -tA >/dev/null <<<"SELECT pg_reload_conf()" || fail dsv-db
  # nginx.conf is a single-file bind mount. git checkout replaces the file, and
  # a running nginx keeps reading the old one, so recreate it every time.
  docker compose up -d --wait --force-recreate --no-deps dsv-nginx || fail dsv-nginx dsv-analytics
  docker compose exec -T dsv-nginx wget -q -O /dev/null http://127.0.0.1/readyz \
    || fail dsv-nginx dsv-app dsv-db
}

# Loads the newest raw-zone data (scripts/pipeline.sh <env> load). A failed
# load keeps the site up on the data it has, unless there's none.
load_data() {
  local env_name=$1 has_rows
  if scripts/pipeline.sh "$env_name" load; then
    return
  fi
  has_rows=$(db_psql -tA <<'SQL'
SELECT EXISTS (SELECT 1 FROM inspections)
SQL
  ) || fail dsv-db
  # Exit 3 tells the Ansible dsv_app role to seed the raw zone and retry.
  if [[ $has_rows != t ]]; then
    error "the data load failed and the site has an empty database. Fix the error above, then rerun."
    exit 3
  fi
  warn "the data load failed; serving the data already in the database"
}

# Reads the search table and its indexes into memory, so the first searches
# after a load don't time out on a small VM. The indexes go into Postgres's
# own cache ('buffer'); the table, bigger than that cache, into the OS's
# ('read'). A failure only warns: the site works, just slower at first.
warm_search_cache() {
  if ! db_psql -tA >/dev/null <<'SQL'
SELECT pg_prewarm('inspections_establishment_name_trgm_idx'),
       pg_prewarm('inspections_establishment_address_trgm_idx'),
       pg_prewarm('inspections', 'read')
SQL
  then
    warn "couldn't warm the search cache; the first searches may be slow"
  fi
}

# Sets Grafana's admin password to the one in .env. Grafana reads that setting
# only when it first creates its database, so without this a password rotated
# in Key Vault never replaces the old one. The password goes in on stdin, which
# keeps it out of the process list. The command prints its whole startup log to
# stdout, so that's dropped. The image has no shell, so the paths its entrypoint
# sets are repeated here.
set_grafana_admin_password() {
  env_secret DSV_ANALYTICS_ADMIN_PASSWORD \
    | docker compose exec -T dsv-analytics grafana cli --homepath /usr/share/grafana \
      --config /etc/grafana/grafana.ini --configOverrides cfg:default.paths.data=/var/lib/grafana \
      admin reset-admin-password --password-from-stdin \
    >/dev/null || fail dsv-analytics
}

# Removes the untagged dsv images that each rebuild leaves behind. Both
# filters keep it to this project: never -a, which would delete other
# projects' images on a workstation. A failure only warns.
prune_dev_images() {
  if ! docker image prune -f --filter dangling=true \
      --filter label=com.docker.compose.project=dsv >/dev/null; then
    warn "couldn't remove the old dsv images"
  fi
}

# Dies if image $1's digest $2 isn't $3, the one the deploy workflow verified the
# signature of. An empty $3 means nothing was verified: a deploy by hand, or a
# release from before CI signed images.
check_verified() {
  [[ -z $3 || $2 == "$3" ]] \
    || die "$1 is $2 in GHCR, but the verified image is $3. Rerun the deploy workflow."
}

# Writes .env, builds and starts the stack, loads stg's raw zone, then
# removes the old dsv images.
deploy_dev() {
  scripts/fetch-secrets.sh dev
  start_stack --build
  load_data dev
  prune_dev_images
  info "dev is running on http://localhost:8080"
}

main() {
  local env_name=${1:-} ref=${2:-} env_type
  env_type=$(env_type_of "$env_name") || usage
  case "$env_type:$ref" in
    dev:) ;;
    stg:main) ;;
    prod:v*) [[ $ref =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || usage ;;
    *) usage ;;
  esac

  cd "$REPO_DIR"
  require_settings "deploy/$env_name.env" "$env_name"
  if [[ $env_name == dev ]]; then
    deploy_dev
    return
  fi

  # 1. Resolve the ref to a commit and image tag without changing anything.
  local commit tag dirty
  git fetch --quiet --prune --tags --force origin
  # Local edits that don't conflict with the target commit would survive the
  # checkout and run under the new version's name. .env files are ignored.
  dirty=$(git status --porcelain --untracked-files=no)
  [[ -z $dirty ]] \
    || die "the checkout has local changes. Commit, stash, or discard them, then rerun:
$dirty"
  if [[ $env_type == stg ]]; then
    commit=$(git rev-parse --verify --quiet "origin/main^{commit}") \
      || die "can't resolve origin/main"
    tag="sha-${commit:0:7}"
  else
    commit=$(git rev-parse --verify --quiet "refs/tags/$ref^{commit}") \
      || die "tag $ref doesn't exist"
    tag=${ref#v}
  fi
  # Set by rel-deploy.yml to the commit you approved. Empty for a deploy by hand.
  [[ -z ${DSV_VERIFIED_COMMIT:-} || $commit == "$DSV_VERIFIED_COMMIT" ]] \
    || die "$ref is commit $commit, but the approved commit is $DSV_VERIFIED_COMMIT. Check who moved the tag before you deploy again."

  # 2. Stop before changing anything if the images aren't published yet.
  # Read each image's digest now, so the deploy runs exactly the image checked
  # here even if someone pushes the tag again later.
  local app_digest pipeline_digest
  app_digest=$(image_digest dsv-app "$tag")
  pipeline_digest=$(image_digest dsv-pipeline "$tag")
  check_verified dsv-app "$app_digest" "${DSV_VERIFIED_APP_DIGEST:-}"
  check_verified dsv-pipeline "$pipeline_digest" "${DSV_VERIFIED_PIPELINE_DIGEST:-}"

  # 3. Check out the code that matches the images.
  check_out "$commit" "$env_name" "$ref"

  # 4. Write .env from Key Vault, pinned to this image tag and digests.
  DSV_VERSION="$tag" DSV_APP_DIGEST="$app_digest" DSV_PIPELINE_DIGEST="$pipeline_digest" \
    scripts/fetch-secrets.sh "$env_name"

  # 5. Pull, start and wait for health, migrate and set the database
  # passwords, then load.
  pull_images "$env_name"
  start_stack --no-build
  load_data "$env_name"
  set_grafana_admin_password
  warm_search_cache

  # 6. Smoke test: start_stack checked nginx reaches the app, and its
  # `up --wait` waited for the tunnel's Compose health check (connected to
  # Cloudflare). Check the VM's network isolation.
  # Containers must not reach IMDS (dsv-imds-block.service).
  # IMDS answers 400 without the header and api-version, which wget would
  # report as a failure, so ask properly: success means it's reachable.
  if docker compose exec -T dsv-nginx wget -q -T 3 -O /dev/null --header "Metadata: true" \
      "http://169.254.169.254/metadata/instance?api-version=2021-02-01" 2>/dev/null; then
    die "a container reached IMDS. Run: sudo systemctl restart dsv-imds-block"
  fi

  docker image prune -af >/dev/null
  # No container keeps the pipeline image (compose run --rm), so prune
  # removed it. Pull it back so the timer doesn't depend on GHCR at 07:30.
  docker compose --profile pipeline pull --quiet dsv-pipeline
  info "$env_name is running $tag ($commit)"
}

main "$@"
