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
    # The pipeline's own uploads have the capitalized name (see data.py).
    query = next(line for line in lines if "--include m" in line)
    assert "metadata.source_last_modified" in query and "metadata.Source_Last_Modified" in query
    updates = [line for line in lines if line.startswith("az storage blob metadata update")]
    dest = "az storage blob metadata update --auth-mode login --account-name stdsvprod01cac001 -c dinesafe"
    assert updates == [
        f"{dest} -n recent/20261112T231507Z/Dinesafe.csv --metadata source_last_modified=2026-11-12T18:12:44.381592 -o none",
        f"{dest} -n recent/20261113T123835Z/Dinesafe.csv --metadata source_last_modified=2026-11-13T08:30:21.904127 -o none",
    ]
    assert first(lines, "az storage blob upload-batch") < first(lines, "az storage blob metadata update")


@pytest.mark.parametrize("name, value", [
    ("recent/20261112T231507Z/Dinesafe.csv", "yesterday"),
    ("recent/other.csv", "2026-11-12T18:12:44.381592"),
])
def test_stops_on_a_source_date_that_is_no_date(admin_env, name, value):
    env, log = admin_env
    env["FAKE_AZ_BLOB_METADATA"] = f"{name}\t{value}"
    result = run([SCRIPT, "prod01", SUB, "stdsvprod01"], env)
    assert result.returncode == 1
    assert "bad name or source_last_modified" in result.stderr
    assert not ran(calls(log), "az storage blob metadata update")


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


def test_success_markers_go_up_last(admin_env):
    """The pipeline trusts a historical folder once it has _SUCCESS, so an
    interrupted copy must not have written one yet."""
    env, log = admin_env
    env["FAKE_AZ_DOWNLOADS"] = ("historical/20261014T153259Z/_SUCCESS historical/20261014T153259Z/2001.csv "
                                "recent/20261112T231507Z/Dinesafe.csv")
    env["FAKE_AZ_BLOB_METADATA"] = "recent/20261112T231507Z/Dinesafe.csv\t2026-11-12T18:12:44.381592"
    result = run([SCRIPT, "prod01", SUB, "stdsvprod01"], env)
    assert result.returncode == 0, result.stderr
    lines = calls(log)
    uploads = [line.removeprefix("uploaded: ") for line in lines if line.startswith("uploaded: ")]
    assert sorted(uploads[:2]) == ["historical/20261014T153259Z/2001.csv", "recent/20261112T231507Z/Dinesafe.csv"]
    assert uploads[2:] == ["historical/20261014T153259Z/_SUCCESS"]
    assert first(lines, "az storage blob metadata update") < first(lines, "uploaded: historical/20261014T153259Z/_SUCCESS")


def test_a_leftover_partial_copy_says_how_to_start_over(admin_env):
    env, _ = admin_env
    env["FAKE_AZ_BLOBS"] = "stdsvprod01=3 stdsvprod01cac001=1"
    result = run([SCRIPT, "prod01", SUB, "stdsvprod01"], env)
    assert "docs/how-to/iac/cut-over-prod01.md" in result.stderr


def test_a_failed_role_cleanup_warns_with_the_command(admin_env):
    env, _ = admin_env
    env["FAKE_AZ_MISSING_ROLE"] = "Storage Blob Data Contributor"
    env["FAKE_AZ_FAIL"] = "role assignment delete"
    result = run([SCRIPT, "prod01", SUB, "stdsvprod01"], env)
    assert result.returncode == 0, result.stderr
    assert "warning: couldn't remove your Storage Blob Data Contributor" in result.stderr
    assert "az role assignment delete --ids" in result.stderr
