"""Supply-chain pins for infra/ansible: Docker's apt key and hash-locked pip files."""
import os
import re
import shutil
import subprocess

import pytest

from helpers import ROOT

ANSIBLE = os.path.join(ROOT, "infra", "ansible")
DOCKER_KEY = os.path.join(ANSIBLE, "roles", "docker", "files", "docker.asc")
DOCKER_TASKS = os.path.join(ANSIBLE, "roles", "docker", "tasks", "main.yml")
DOCKER_FINGERPRINT = "9DC858229FC7DD38854AE2D88D81803C0EBFCD88"
AZ_LOCK = os.path.join(ANSIBLE, "requirements-azcollection.lock")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def requirement_blocks(text):
    """Each requirement with its continuation lines (comments dropped)."""
    joined = re.sub(r"\\\n", " ", text)
    return [line for line in joined.splitlines() if line.strip() and not line.lstrip().startswith("#")]


# ---------------------------------------------------------------- Docker key

@pytest.mark.skipif(shutil.which("gpg") is None, reason="gpg not installed")
def test_docker_key_has_the_known_fingerprint():
    out = subprocess.run(["gpg", "--show-keys", "--with-colons", DOCKER_KEY],
                         capture_output=True, text=True, check=True).stdout
    fingerprints = [line.split(":")[9] for line in out.splitlines() if line.startswith("fpr")]
    assert fingerprints[0] == DOCKER_FINGERPRINT


def test_docker_role_installs_the_committed_key_before_the_repository():
    tasks = read(DOCKER_TASKS)
    assert "src: docker.asc" in tasks
    assert "dest: /etc/apt/keyrings/docker.asc" in tasks
    assert "path: /etc/apt/keyrings" in tasks
    assert tasks.index("dest: /etc/apt/keyrings/docker.asc") < tasks.index("deb822_repository")
    assert "signed_by: /etc/apt/keyrings/docker.asc" in tasks


def test_no_ansible_file_downloads_dockers_key():
    for dirpath, _, files in os.walk(ANSIBLE):
        if "collections" in dirpath.split(os.sep):
            continue
        for name in files:
            path = os.path.join(dirpath, name)
            try:
                assert "download.docker.com/linux/ubuntu/gpg" not in read(path), path
            except UnicodeDecodeError:
                pass


# ---------------------------------------------------------------- pip locks

def test_requirements_in_keeps_the_top_level_pins():
    text = read(os.path.join(ANSIBLE, "requirements.in"))
    assert text.startswith("# Ansible for make dsv-vms")
    assert "ansible-core==" in text and "ansible-lint==" in text


@pytest.mark.parametrize("path", [os.path.join(ANSIBLE, "requirements.txt"), AZ_LOCK])
def test_lock_files_hash_every_requirement(path):
    text = read(path)
    assert "pip-compile" in text
    blocks = requirement_blocks(text)
    assert blocks
    for block in blocks:
        assert "==" in block and "--hash=sha256:" in block, block


def test_azcollection_lock_says_how_to_regenerate():
    first = read(AZ_LOCK).splitlines()[0]
    assert first.startswith("#") and "regenerate" in first.lower()


def test_make_installs_both_locks_with_require_hashes():
    mk = read(os.path.join(ROOT, "infra", "make", "dsv.mk")).replace("\\\n", " ")
    prereqs = re.search(r"^\$\(INFRA_TOOLS\):(.*)$", mk, re.M).group(1)
    assert "infra/ansible/requirements-azcollection.lock" in prereqs
    assert "--require-hashes -r infra/ansible/requirements.txt" in mk
    assert "--require-hashes -r infra/ansible/requirements-azcollection.lock" in mk
    assert "azcollection/requirements.txt" not in mk
