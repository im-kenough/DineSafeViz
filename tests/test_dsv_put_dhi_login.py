"""infra/scripts/dsv-put-dhi-login.sh with a fake az."""
import pytest

from helpers import ROOT, SECRETS, calls, ran, run

SCRIPT = ROOT / "infra" / "scripts" / "dsv-put-dhi-login.sh"
LOGIN = {name: SECRETS[name] for name in ("dsv-dhi-username", "dsv-dhi-token")}


@pytest.fixture
def dhi_env(tmp_path, sp_env):
    env, log = sp_env
    kv = tmp_path / "kv"
    kv.mkdir()
    env |= {
        "DHI_USERNAME": LOGIN["dsv-dhi-username"],
        "DHI_TOKEN": LOGIN["dsv-dhi-token"],
        "FAKE_AZ_KV_SECRETS_DIR": str(kv),
    }
    return env, log, kv


def test_stores_the_login_in_the_env_vault(dhi_env):
    env, log, kv = dhi_env
    result = run([SCRIPT], env)
    assert result.returncode == 0, result.stderr
    assert {f.name: f.read_text() for f in kv.iterdir()} == LOGIN
    sets = [line for line in calls(log) if line.startswith("az keyvault secret set")]
    assert len(sets) == 2
    assert all("--vault-name kv-dsv-stg02-cac-001" in line for line in sets)
    assert LOGIN["dsv-dhi-token"] not in log.read_text() + result.stdout + result.stderr


def test_rerun_writes_no_new_version(dhi_env):
    env, log, kv = dhi_env
    for name, value in LOGIN.items():
        (kv / name).write_text(value)
    assert run([SCRIPT], env).returncode == 0
    assert not ran(calls(log), "az keyvault secret set")


@pytest.mark.parametrize("missing", ["DHI_USERNAME", "DHI_TOKEN"])
def test_missing_login_says_where_to_put_it(dhi_env, missing):
    env, log, _ = dhi_env
    del env[missing]
    result = run([SCRIPT], env)
    assert result.returncode == 1
    assert "stg02.env" in result.stderr
    assert calls(log) == []
