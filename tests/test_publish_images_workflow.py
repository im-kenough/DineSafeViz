"""ci.yml pushes the exact image Trivy scanned, and never replaces a release tag.

Runs the job's scripts with a fake docker. Reads the workflow as plain text
(no YAML library in CI).
"""
import os

import pytest

from helpers import calls, run, run_scripts
from test_e2e_workflow import has_line, job

BUILD_SCAN = job("build-scan")
PUBLISH = job("publish-images")
IMAGE = "ghcr.io/im-kenough/dsv-app"
SCANNED = "scan/dsv-app:0123abc"

# Prints FAKE_INSPECT and fails with FAKE_INSPECT_EXIT for imagetools inspect.
FAKE_DOCKER = """#!/usr/bin/env bash
echo "docker $*" >> "$FAKE_LOG"
if [[ $1 == buildx ]]; then
  echo "$FAKE_INSPECT"
  exit "$FAKE_INSPECT_EXIT"
fi
"""


@pytest.fixture
def publish(tmp_path):
    """Runs the push script on the given tags; returns (result, docker calls)."""
    [script] = [s for s in run_scripts(PUBLISH) if "docker push" in s]
    fake = tmp_path / "docker"
    fake.write_text(FAKE_DOCKER)
    fake.chmod(0o755)
    log = tmp_path / "calls.log"
    log.touch()

    def _publish(tags, inspect="", inspect_exit="1"):
        (tmp_path / "tags.txt").write_text("".join(f"{IMAGE}:{tag}\n" for tag in tags))
        env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "FAKE_LOG": str(log), "SCANNED": SCANNED,
               "FAKE_INSPECT": inspect, "FAKE_INSPECT_EXIT": inspect_exit}
        return run(["bash", "-c", script], env, cwd=tmp_path), calls(log)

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
    result, lines = publish(["main", "sha-0123abc"])
    assert result.returncode == 0, result.stderr
    assert lines[0].startswith("docker load ")
    assert f"docker tag {SCANNED} {IMAGE}:main" in lines
    assert pushes(lines) == ["main", "sha-0123abc"]


# X.Y.Z goes last, so once it exists the release's other tag does too.
def test_a_new_release_pushes_its_full_version_last(publish):
    result, lines = publish(["0.9.0", "0.9"], inspect=f"ERROR: {IMAGE}:0.9.0: not found")
    assert result.returncode == 0, result.stderr
    assert pushes(lines) == ["0.9", "0.9.0"]


def test_a_published_release_is_never_replaced(publish):
    result, lines = publish(["0.9.0", "0.9"], inspect="Name: ...", inspect_exit="0")
    assert result.returncode == 0, result.stderr
    assert "already published" in result.stdout
    assert pushes(lines) == []


def test_a_failed_lookup_is_not_taken_for_a_new_release(publish):
    result, lines = publish(["0.9.0", "0.9"], inspect="ERROR: 503 Service Unavailable")
    assert result.returncode != 0
    assert pushes(lines) == []
