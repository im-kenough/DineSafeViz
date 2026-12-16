"""infra/scripts/bootstrap/dsv-copy-raw-zone.sh with a fake az (tests/fakes)."""
import pytest

from helpers import ROOT, calls, first, ran, run

SCRIPT = ROOT / "infra" / "scripts" / "bootstrap" / "dsv-copy-raw-zone.sh"
SUB = "00000000-0000-0000-0000-00000000000b"


@pytest.fixture
def admin_env(fake_env):
    """fake_env as a signed-in user, with 3 blobs in the old account and none in the new."""
    env, log = fake_env
    env["FAKE_AZ_BLOBS"] = "stdsvprod01=3"
    env["FAKE_AZ_UPLOAD_COUNT"] = "3"
    return env, log


@pytest.mark.parametrize("args", [(), ("prod01", SUB), ("prod1", SUB, "stdsvprod01"),
                                  ("prod01", "sub-dsv-prod01", "stdsvprod01"), ("prod01", SUB, "St-Bad")])
def test_rejects_bad_arguments(admin_env, args):
    env, log = admin_env
    assert run([SCRIPT, *args], env).returncode == 2
    assert calls(log) == []


def test_copies_into_the_envs_raw_zone_and_removes_its_roles(admin_env):
    env, log = admin_env
    env["FAKE_AZ_MISSING_ROLE"] = "Storage Blob Data Contributor"
    result = run([SCRIPT, "prod01", SUB, "stdsvprod01"], env)
    assert result.returncode == 0, result.stderr
    lines = calls(log)
    assert ran(lines, "az storage account show --subscription " + SUB + " -g rg-dsv-prod01-cac-001 -n stdsvprod01cac001")
    assert ran(lines, "az storage blob download-batch --auth-mode login --account-name stdsvprod01 -s dinesafe")
    assert ran(lines, "az storage blob upload-batch --auth-mode login --account-name stdsvprod01cac001 -d dinesafe")
    # Only the missing role is added, and only that one is removed at exit.
    creates = [line for line in lines if line.startswith("az role assignment create")]
    assert len(creates) == 1 and "--role Storage Blob Data Contributor" in creates[0]
    assert "/containers/dinesafe" in creates[0]
    assert ran(lines, "az role assignment delete")
    assert "copied 3 blobs from stdsvprod01 to stdsvprod01cac001" in result.stdout


def test_copies_each_recent_files_source_date(admin_env):
    # upload-batch copies content only. The pipeline needs each recent file's
    # source_last_modified metadata, or its daily freshness check fails.
    env, log = admin_env
    env["FAKE_AZ_BLOB_METADATA"] = ("recent/20261112T231507Z/Dinesafe.csv\t2026-11-12T18:12:44.381592\n"
                                    "recent/20261113T123835Z/Dinesafe.csv\t2026-11-13T08:30:21.904127")
    result = run([SCRIPT, "prod01", SUB, "stdsvprod01"], env)
    assert result.returncode == 0, result.stderr
    lines = calls(log)
    assert ran(lines, "az storage blob list --auth-mode login --account-name stdsvprod01 -c dinesafe "
                      "--prefix recent/ --include m")
    updates = [line for line in lines if line.startswith("az storage blob metadata update")]
    dest = "az storage blob metadata update --auth-mode login --account-name stdsvprod01cac001 -c dinesafe"
    assert updates == [
        f"{dest} -n recent/20261112T231507Z/Dinesafe.csv --metadata source_last_modified=2026-11-12T18:12:44.381592 -o none",
        f"{dest} -n recent/20261113T123835Z/Dinesafe.csv --metadata source_last_modified=2026-11-13T08:30:21.904127 -o none",
    ]
    assert first(lines, "az storage blob upload-batch") < first(lines, "az storage blob metadata update")


def test_refuses_a_raw_zone_that_has_data(admin_env):
    env, log = admin_env
    env["FAKE_AZ_BLOBS"] = "stdsvprod01=3 stdsvprod01cac001=1"
    result = run([SCRIPT, "prod01", SUB, "stdsvprod01"], env)
    assert result.returncode == 1
    assert "already has 1 blobs" in result.stderr
    assert not ran(calls(log), "az storage blob upload-batch")


def test_fails_when_the_counts_differ_after_the_copy(admin_env):
    env, log = admin_env
    env["FAKE_AZ_UPLOAD_COUNT"] = "2"
    result = run([SCRIPT, "prod01", SUB, "stdsvprod01"], env)
    assert result.returncode == 1
    assert "has 2 blobs, expected 3" in result.stderr


def test_refuses_a_service_principal_login(admin_env):
    env, log = admin_env
    env["FAKE_AZ_USER_TYPE"] = "servicePrincipal"
    result = run([SCRIPT, "prod01", SUB, "stdsvprod01"], env)
    assert result.returncode == 1
    assert "sign in as dsv-admin01" in result.stderr
