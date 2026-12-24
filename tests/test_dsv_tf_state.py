"""infra/scripts/bootstrap/dsv-tf-state.sh with a fake az (tests/fakes)."""
import pytest

from helpers import ROOT, calls, first, run

SCRIPT = ROOT / "infra" / "scripts" / "bootstrap" / "dsv-tf-state.sh"
SUB = "00000000-0000-0000-0000-00000000000b"
APP = "00000000-0000-0000-0000-00000000000c"


@pytest.mark.parametrize("args", [(), ("stg02", SUB), ("stg02", SUB, APP), ("stg02", SUB, "203.0.113.7/32"),
                                  ("stg02", SUB, "203.0.113.7", "my-app")])
def test_rejects_bad_arguments(fake_env, args):
    env, log = fake_env
    assert run([SCRIPT, *args], env).returncode == 2
    assert calls(log) == []


def test_firewall_allows_the_home_ip_then_denies_the_rest(fake_env):
    env, log = fake_env
    result = run([SCRIPT, "stg02", SUB, "203.0.113.7", APP], env)
    assert result.returncode == 0, result.stderr
    lines = calls(log)
    account = f"--subscription {SUB} -g rg-iac-stg02-cac-001"
    allow = first(lines, f"az storage account network-rule add {account} --account-name stiacstg02cac001 --ip-address 203.0.113.7")
    deny = first(lines, f"az storage account update {account} -n stiacstg02cac001 --default-action Deny")
    # Allowed first, so a rerun on a live account never locks you out.
    assert allow < deny < first(lines, "az storage container create")


def test_rerun_with_a_new_home_ip_removes_the_old_one(fake_env):
    env, log = fake_env
    result = run([SCRIPT, "stg02", SUB, "198.51.100.23", APP], env | {"FAKE_AZ_STATE_IPS": "203.0.113.7\n198.51.100.23"})
    assert result.returncode == 0, result.stderr
    lines = calls(log)
    removed = [line for line in lines if line.startswith("az storage account network-rule remove")]
    assert len(removed) == 1
    assert "--account-name stiacstg02cac001 --ip-address 203.0.113.7" in removed[0]
    assert first(lines, "az storage account network-rule add") < lines.index(removed[0])
