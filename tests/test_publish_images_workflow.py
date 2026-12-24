"""ci.yml pushes the exact image Trivy scanned, signs it with its SBOM, and never
replaces a release tag.

Runs the job's scripts with a fake docker. Reads the workflow as plain text
(no YAML library in CI).
"""
import json
import os
import re

import pytest

from helpers import calls, run, run_scripts
from test_e2e_workflow import CI, has_line, job

BUILD_SCAN = job("build-scan")
PUBLISH = job("publish-images")
IMAGE = "ghcr.io/im-kenough/dsv-app"
SCANNED = "scan/dsv-app:0123abc"
DIGEST = "sha256:" + "a" * 64

# Prints FAKE_INSPECT and fails with FAKE_INSPECT_EXIT for imagetools inspect.
# Ends a push with FAKE_DIGEST, like the real one.
FAKE_DOCKER = """#!/usr/bin/env bash
echo "docker $*" >> "$FAKE_LOG"
if [[ $1 == buildx ]]; then
  echo "$FAKE_INSPECT"
  exit "$FAKE_INSPECT_EXIT"
elif [[ $1 == push ]]; then
  echo "${2##*:}: digest: $FAKE_DIGEST size: 1234"
fi
"""


def step(body, name):
    """The text of one step of a job, from its name to the next step."""
    return re.search(rf"^      - name: {re.escape(name)}\n(?:(?!      - ).*\n)*", body, re.MULTILINE)[0]


@pytest.fixture
def publish(tmp_path):
    """Runs the push script on the given tags; returns (result, docker calls, step outputs)."""
    [script] = [s for s in run_scripts(PUBLISH) if "docker load" in s]
    fake = tmp_path / "docker"
    fake.write_text(FAKE_DOCKER)
    fake.chmod(0o755)
    log = tmp_path / "calls.log"
    log.touch()
    output = tmp_path / "github_output"
    output.touch()

    def _publish(tags, inspect="", inspect_exit="1", digest=DIGEST):
        (tmp_path / "tags.txt").write_text("".join(f"{IMAGE}:{tag}\n" for tag in tags))
        env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "FAKE_LOG": str(log), "SCANNED": SCANNED,
               "FAKE_INSPECT": inspect, "FAKE_INSPECT_EXIT": inspect_exit, "FAKE_DIGEST": digest,
               "GITHUB_OUTPUT": str(output)}
        return run(["bash", "-c", script], env, cwd=tmp_path), calls(log), calls(output)

    return _publish


def pushes(lines):
    return [line.rsplit(":", 1)[1] for line in lines if line.startswith("docker push ")]


def test_publish_never_builds():
    assert "build-push-action" not in PUBLISH
    assert "docker build " not in PUBLISH


def test_the_scanned_image_is_saved_after_the_gate():
    gate = BUILD_SCAN.index("Fail on fixable CRITICAL vulnerabilities")
    assert gate < BUILD_SCAN.index("docker save")
    assert has_line(BUILD_SCAN, r"^          SCANNED: scan/\$\{\{ matrix\.image \}\}:\$\{\{ github\.sha \}\}$")


def test_main_pushes_the_scanned_image_under_every_tag(publish):
    result, lines, outputs = publish(["main", "sha-0123abc"])
    assert result.returncode == 0, result.stderr
    assert lines[0].startswith("docker load ")
    assert f"docker tag {SCANNED} {IMAGE}:main" in lines
    assert pushes(lines) == ["main", "sha-0123abc"]
    assert outputs == [f"digest={DIGEST}"]


# X.Y.Z goes last, so once it exists, it's signed and the X.Y tag exists too.
def test_a_new_release_leaves_its_full_version_for_after_signing(publish):
    result, lines, outputs = publish(["0.9.0", "0.9"], inspect=f"ERROR: {IMAGE}:0.9.0: not found")
    assert result.returncode == 0, result.stderr
    assert pushes(lines) == ["0.9"]
    assert outputs == [f"digest={DIGEST}", f"release={IMAGE}:0.9.0"]


def test_the_full_version_is_pushed_after_both_signatures(tmp_path):
    last = step(PUBLISH, "Push the release tag")
    assert PUBLISH.rindex("uses: actions/attest@") < PUBLISH.index(last)
    assert has_line(last, r"^        if: steps\.push\.outputs\.release != ''$")
    assert has_line(last, r"^          RELEASE: \$\{\{ steps\.push\.outputs\.release \}\}$")
    [script] = run_scripts(last)
    fake, log = tmp_path / "docker", tmp_path / "calls.log"
    fake.write_text(FAKE_DOCKER)
    fake.chmod(0o755)
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "FAKE_LOG": str(log), "FAKE_DIGEST": DIGEST,
           "SCANNED": SCANNED, "RELEASE": f"{IMAGE}:0.9.0"}
    assert run(["bash", "-c", script], env).returncode == 0
    assert calls(log) == [f"docker tag {SCANNED} {IMAGE}:0.9.0", f"docker push {IMAGE}:0.9.0"]


@pytest.mark.parametrize("digest", ["", "sha256:abc", "sha256:" + "A" * 64])
def test_a_push_without_a_valid_digest_fails(publish, digest):
    result, _, outputs = publish(["main", "sha-0123abc"], digest=digest)
    assert result.returncode != 0
    assert outputs == []


def test_a_published_release_is_never_replaced(publish):
    result, lines, outputs = publish(["0.9.0", "0.9"], inspect="Name: ...", inspect_exit="0")
    assert result.returncode == 0, result.stderr
    assert "already published" in result.stdout
    assert pushes(lines) == []
    assert outputs == []  # so the signing steps are skipped


def test_a_failed_lookup_is_not_taken_for_a_new_release(publish):
    result, lines, _ = publish(["0.9.0", "0.9"], inspect="ERROR: 503 Service Unavailable")
    assert result.returncode != 0
    assert pushes(lines) == []


# --- SBOM -------------------------------------------------------------------------

STRIP = "Remove maintainers' names from the SBOM"


def test_the_sbom_is_made_from_the_scanned_image_after_the_gate():
    sbom = step(BUILD_SCAN, "Make the SBOM (Syft)")
    assert "uses: anchore/sbom-action@" in sbom
    assert has_line(sbom, r"^        if: github\.event_name != 'pull_request'$")
    assert has_line(sbom, r"^          image: scan/\$\{\{ matrix\.image \}\}:\$\{\{ github\.sha \}\}$")
    assert has_line(sbom, r"^          format: spdx-json$")
    assert has_line(sbom, r"^          output-file: sbom\.spdx\.json$")
    assert has_line(sbom, r"^          upload-artifact: false$")
    assert has_line(sbom, r"^          upload-release-assets: false$")
    order = [BUILD_SCAN.index(name) for name in (
        "Fail on fixable CRITICAL vulnerabilities", "Make the SBOM", "Save the scanned image", STRIP,
        "Upload the scanned image")]
    assert order == sorted(order)


def test_maintainers_are_removed_from_the_sbom(tmp_path):
    strip = step(BUILD_SCAN, STRIP)
    assert has_line(strip, r"^        if: github\.event_name != 'pull_request'$")
    package = {"name": "busybox", "versionInfo": "1.37", "licenseDeclared": "GPL-2.0-only"}
    sbom = {"spdxVersion": "SPDX-2.3", "packages": [
        package | {"supplier": "Person: A (a@example.com)", "originator": "Person: B (b@example.com)"}, package],
        "files": [{"fileName": "/bin/busybox"}]}
    (tmp_path / "sbom.spdx.json").write_text(json.dumps(sbom))
    (tmp_path / "scanned").mkdir()
    result = run(["bash", "-c", run_scripts(strip)[0]], {"PATH": os.environ["PATH"]}, cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert json.loads((tmp_path / "scanned/sbom.spdx.json").read_text()) == sbom | {"packages": [package, package]}


# --- Signing ----------------------------------------------------------------------

def test_only_publish_images_can_sign():
    assert CI.count("attestations: write") == 1
    assert has_line(PUBLISH, r"^      attestations: write$")
    assert has_line(PUBLISH, r"^      id-token: write$")
    assert "attestations:" not in BUILD_SCAN and "id-token:" not in BUILD_SCAN


@pytest.mark.parametrize("name, sbom", [("Sign the build provenance", False), ("Sign the SBOM", True)])
def test_the_pushed_digest_is_signed(name, sbom):
    assert PUBLISH.count("uses: actions/attest@") == 2
    sign = step(PUBLISH, name)
    assert "uses: actions/attest@" in sign
    assert has_line(sign, r"^        if: steps\.push\.outputs\.digest != ''$")
    assert has_line(sign, r"^          subject-name: \$\{\{ env\.REGISTRY \}\}/\$\{\{ matrix\.image \}\}$")
    assert has_line(sign, r"^          subject-digest: \$\{\{ steps\.push\.outputs\.digest \}\}$")
    assert has_line(sign, r"^          push-to-registry: true$")
    assert has_line(sign, r"^          create-storage-record: false$")
    assert has_line(sign, r"^          sbom-path: sbom\.spdx\.json$") == sbom
