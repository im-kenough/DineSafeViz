"""Fixtures for the repo-level tests. Helpers live in helpers.py and db_helpers.py."""
import os
import shutil

import pytest

from helpers import FAKES, ROOT, SECRETS

# The browser tests need a running stack and Playwright, so only
# scripts/e2e.sh runs them (it sets DSV_E2E_URL). Plain `pytest tests`,
# as in CI's Test job, skips the folder.
collect_ignore = [] if os.environ.get("DSV_E2E_URL") else ["e2e"]


# Containers that several tests share. With pytest-xdist (-n auto --dist loadgroup),
# each worker would start its own copy, so tests that share one run on one worker.
SHARED_CONTAINERS = ("ready_db", "own_db", "vm_nginx", "local_nginx")


def pytest_collection_modifyitems(items):
    for item in items:
        for name in SHARED_CONTAINERS:
            if name in item.fixturenames:
                item.add_marker(pytest.mark.xdist_group(name))


@pytest.fixture
def fake_env(tmp_path):
    """An environment with the command fakes in tests/fakes first on PATH.

    Returns (env, log_path). Each fake appends its command line to the log,
    so tests can check what ran and in what order.
    """
    log = tmp_path / "calls.log"
    log.touch()
    env = {
        "PATH": f"{FAKES}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "FAKE_LOG": str(log),
    }
    return env, log


@pytest.fixture
def sp_env(tmp_path, fake_env):
    """fake_env plus what dsv-env.sh sets for stg02: DSV_ENV, the name parts
    from envs/stg02/naming.conf, and the service principal's ARM_* keys,
    already signed in to the fake az.

    Returns (env, log_path).
    """
    env, log = fake_env
    client_id = "3f6a9c52-8d17-4be0-a2c4-71e5d0b8f396"
    env |= {
        "DSV_ENV": "stg02",
        "DSV_WORKLOAD": "dsv",
        "DSV_REGION_CODE": "cac",
        "DSV_INSTANCE": "001",
        "ARM_CLIENT_ID": client_id,
        "ARM_CLIENT_SECRET": "sp-secret",
        "ARM_TENANT_ID": "b91e47d3-52c8-4a60-9f1b-e3d7a08c4f25",
        "ARM_SUBSCRIPTION_ID": "7c04e8a1-d6b3-4f92-85a7-2e19f0c3b648",
        "AZURE_CONFIG_DIR": str(tmp_path / "az"),
        "FAKE_AZ_USER": client_id,  # already signed in, so az_login skips login
    }
    return env, log


@pytest.fixture
def vm_repo(tmp_path, fake_env):
    """A copy of scripts/, deploy/ (examples copied to the real names) and
    src/dsv-db/, run with fake_env and a fake Key Vault holding SECRETS.

    Returns (repo_dir, env, log_path).
    """
    repo = tmp_path / "repo"
    shutil.copytree(ROOT / "scripts", repo / "scripts")
    shutil.copytree(ROOT / "deploy", repo / "deploy")
    shutil.copytree(ROOT / "src" / "dsv-db", repo / "src" / "dsv-db")
    # The real settings files are gitignored; the operator copies them from
    # the committed examples, as the VM setup guide says.
    for example in (repo / "deploy").glob("*.env-example"):
        shutil.copy(example, example.with_suffix(".env"))
    secrets_dir = tmp_path / "secrets"
    secrets_dir.mkdir()
    for name, value in SECRETS.items():
        (secrets_dir / name).write_text(value)
    env, log = fake_env
    env["FAKE_SECRETS_DIR"] = str(secrets_dir)
    return repo, env, log


@pytest.fixture(scope="session")
def ready_db():
    """A started, ready, fully migrated Postgres container, shared by the DB
    tests in the run and removed at the end. Fixtures that add rows clear the
    tables first. Tests that change roles, grants or the schema use their own
    container instead (own_db in test_db_init.py)."""
    # Imported here so only DB tests need psycopg2 and db_helpers' file parsing.
    from db_helpers import migrated_db

    with migrated_db() as name:
        yield name
