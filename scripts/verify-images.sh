#!/usr/bin/env bash
# Verifies that ci.yml built and signed both images, before a deploy. The
# deploy-stg job (ci.yml) and rel-deploy.yml run it on the GitHub runner.
#
# Usage: scripts/verify-images.sh <image tag>     (like sha-e2aff13 or 0.9.1)
#
# Needs gh with a token in GH_TOKEN. Prints app_digest=... and
# pipeline_digest=... to stdout, ready for $GITHUB_OUTPUT, and everything else
# to stderr. If either image fails, it prints no digests and exits non-zero.
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

REPO=im-kenough/DineSafeViz

# Dies unless ci.yml signed the build provenance of image $1 at digest $2.
verify_signature() {
  gh attestation verify "oci://ghcr.io/im-kenough/$1@$2" -R "$REPO" \
    --signer-workflow "$REPO/.github/workflows/ci.yml" >&2 \
    || die "can't verify that ci.yml signed $1@$2"
}

main() {
  if (($# != 1)); then
    echo "usage: verify-images.sh <image tag>" >&2
    exit 2
  fi
  local app_digest pipeline_digest
  app_digest=$(image_digest dsv-app "$1")
  pipeline_digest=$(image_digest dsv-pipeline "$1")
  verify_signature dsv-app "$app_digest"
  verify_signature dsv-pipeline "$pipeline_digest"
  echo "app_digest=$app_digest"
  echo "pipeline_digest=$pipeline_digest"
}

main "$@"
