"""infra/scripts/dsv-put-tunnel-token.sh with fake curl (Cloudflare) and az."""
import json

import pytest

from helpers import ROOT, SECRETS, calls, ran, run

SCRIPT = ROOT / "infra" / "scripts" / "dsv-put-tunnel-token.sh"
API_TOKEN = "cf-api-token-value"
SP_SECRET = "sp~secret.value-1"
TUNNEL_TOKEN = SECRETS["dsv-tunnel-token"]
# Cloudflare account IDs are 32 hex characters; tunnel IDs are UUIDs.
CF_ACCOUNT = "7cc5d10bfff724bf50489859a5f3df8b"
TUNNEL_ID = "4e1b7c2a-93d0-4f6e-8a15-b02c9d3e7f64"


def tunnels(*ids):
    return json.dumps({"success": True, "result": [{"id": i, "name": "tunnel-dsv-stg02-cac-001"} for i in ids]})


@pytest.fixture
def cf_env(tmp_path, sp_env):
    env, log = sp_env
    kv = tmp_path / "kv"
    kv.mkdir()
    del env["FAKE_AZ_USER"]  # signed out, so the script signs in
    env |= {
        "CLOUDFLARE_API_TOKEN": API_TOKEN,
        "TF_VAR_cloudflare_account_id": CF_ACCOUNT,
        "ARM_CLIENT_SECRET": SP_SECRET,
        "FAKE_CF_API_TOKEN": API_TOKEN,
        "FAKE_CF_TUNNELS": tunnels(TUNNEL_ID),
        "FAKE_CF_TUNNEL_TOKEN": TUNNEL_TOKEN,
        "FAKE_AZ_SP_SECRET": SP_SECRET,
        "FAKE_AZ_KV_SECRETS_DIR": str(kv),
    }
    return env, log, kv / "dsv-tunnel-token"


def put(env):
    return run([SCRIPT], env)


def test_stores_the_tunnel_token_in_the_env_vault(cf_env):
    env, log, kv = cf_env
    result = put(env)
    assert result.returncode == 0, result.stderr
    assert kv.read_text() == TUNNEL_TOKEN
    line = next(x for x in calls(log) if x.startswith("az keyvault secret set"))
    assert "--vault-name kv-dsv-stg02-cac-001" in line
    assert "-n dsv-tunnel-token" in line


def test_finds_the_tunnel_by_name(cf_env):
    env, log, _ = cf_env
    assert put(env).returncode == 0
    text = log.read_text()
    assert f"accounts/{CF_ACCOUNT}/cfd_tunnel?name=tunnel-dsv-stg02-cac-001&is_deleted=false" in text
    assert f"accounts/{CF_ACCOUNT}/cfd_tunnel/{TUNNEL_ID}/token" in text


def test_no_secret_is_ever_on_a_command_line(cf_env):
    env, log, _ = cf_env
    assert put(env).returncode == 0
    text = log.read_text()  # every curl and az command line
    assert API_TOKEN not in text
    assert TUNNEL_TOKEN not in text
    assert SP_SECRET not in text
    assert f"az login --service-principal --username {env['ARM_CLIENT_ID']} --tenant {env['ARM_TENANT_ID']} --password @/dev/fd/" in text


def test_already_signed_in_skips_login(cf_env):
    env, log, _ = cf_env
    assert put(env | {"FAKE_AZ_USER": env["ARM_CLIENT_ID"]}).returncode == 0
    assert not ran(calls(log), "az login")


def test_rerun_writes_no_new_version(cf_env):
    env, log, kv = cf_env
    kv.write_text(TUNNEL_TOKEN)
    result = put(env)
    assert result.returncode == 0, result.stderr
    assert "already has" in result.stdout
    assert not ran(calls(log), "az keyvault secret set")


@pytest.mark.parametrize("found", [(), (TUNNEL_ID, "a8d02f61-5e3c-4b79-9c14-60f7b2e8d3a5")])
def test_needs_exactly_one_tunnel(cf_env, found):
    env, log, kv = cf_env
    result = put(env | {"FAKE_CF_TUNNELS": tunnels(*found)})
    assert result.returncode == 1
    assert "tunnel-dsv-stg02-cac-001" in result.stderr
    assert not kv.exists()


def test_cloudflare_error_is_explained(cf_env):
    env, _, kv = cf_env
    result = put(env | {"CLOUDFLARE_API_TOKEN": "wrong"})
    assert result.returncode == 1
    assert "Authentication error" in result.stderr
    assert "expected one Cloudflare tunnel" not in result.stderr  # stopped at the API error
    assert not kv.exists()


def test_bad_sp_secret_stops_before_writing(cf_env):
    env, _, kv = cf_env
    result = put(env | {"FAKE_AZ_SP_SECRET": "other"})
    assert result.returncode == 1
    assert "az login" in result.stderr
    assert not kv.exists()


def test_must_run_through_dsv_env(cf_env):
    env, log, _ = cf_env
    del env["DSV_ENV"]
    result = put(env)
    assert result.returncode == 1
    assert "dsv-env.sh" in result.stderr
    assert calls(log) == []


def test_signs_out_so_the_sp_secret_leaves_no_copy_on_disk(cf_env):
    """az login --service-principal saves the secret in AZURE_CONFIG_DIR."""
    env, log, _ = cf_env
    assert put(env).returncode == 0
    assert calls(log)[-1] == "az logout"


def test_signs_out_even_when_it_fails(cf_env):
    env, log, _ = cf_env
    result = put(env | {"FAKE_CF_TUNNELS": tunnels()})
    assert result.returncode == 1
    assert "az logout" not in calls(log)  # failed before signing in
    kv_fail = put(env | {"FAKE_AZ_KV_SECRETS_DIR": "/nonexistent/dir"})
    assert kv_fail.returncode == 1
    assert calls(log)[-1] == "az logout"
