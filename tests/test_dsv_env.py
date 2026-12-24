"""infra/scripts/dsv-env.sh: loads one env's settings, then runs a command."""
import os
import re

import pytest

from helpers import ROOT, run

DSV_ENV = ROOT / "infra" / "scripts" / "dsv-env.sh"

SETTINGS = {
    "ARM_TENANT_ID": "00000000-0000-0000-0000-00000000000a",
    "ARM_SUBSCRIPTION_ID": "00000000-0000-0000-0000-00000000000b",
    "ARM_CLIENT_ID": "00000000-0000-0000-0000-00000000000c",
    "ARM_CLIENT_SECRET": "sp~secret.value-1",
    "CLOUDFLARE_API_TOKEN": "cf-api-token-value",
    "TF_VAR_cloudflare_account_id": "0123456789abcdef0123456789abcdef",
    "TF_VAR_home_ip": "203.0.113.7",
    "TF_VAR_operator_group_object_id": "00000000-0000-0000-0000-00000000000d",
    "DHI_USERNAME": "dhi-user",
    "DHI_TOKEN": "dhi-token-value",
}


@pytest.fixture
def config(tmp_path):
    """A home dir with a complete, private ~/.config/dsv/stg02.env and an SSH key."""
    home = tmp_path / "home"
    config_dir = home / ".config" / "dsv"
    config_dir.mkdir(parents=True)
    key = home / "id_test"
    key.write_text("PRIVATE\n")
    (home / "id_test.pub").write_text("ssh-ed25519 AAAATEST test\n")
    lines = [f"{k}='{v}'" for k, v in SETTINGS.items()] + [f"DSV_SSH_KEY='{key}'"]
    settings = config_dir / "stg02.env"
    settings.write_text("\n".join(lines) + "\n")
    settings.chmod(0o600)
    env = {"PATH": os.environ["PATH"], "HOME": str(home)}
    return env, settings


def dsv_env(env, *args):
    return run([DSV_ENV, *args], env)


def exported(result):
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)


@pytest.mark.parametrize("args", [
    (), ("stg02",), ("stg", "true"), ("dev", "true"), ("stg2", "true"),
    ("prod001", "true"), ("../stg02", "true"),
])
def test_rejects_bad_arguments(config, args):
    env, _ = config
    result = dsv_env(env, *args)
    assert result.returncode == 2
    assert "usage" in result.stderr


def test_runs_the_command_with_settings_and_derived_values(config):
    env, _ = config
    result = dsv_env(env, "stg02", "env")
    assert result.returncode == 0, result.stderr
    out = exported(result)
    home = env["HOME"]
    assert out["ARM_CLIENT_SECRET"] == "sp~secret.value-1"
    assert out["DSV_ENV"] == "stg02"
    assert out["TF_VAR_env"] == "stg02"
    # From the committed infra/terraform/dsv/envs/stg02/naming.conf.
    assert out["DSV_WORKLOAD"] == out["TF_VAR_workload"] == "dsv"
    assert out["DSV_LOCATION"] == out["TF_VAR_location"] == "canadacentral"
    assert out["DSV_REGION_CODE"] == out["TF_VAR_region_code"] == "cac"
    assert out["DSV_INSTANCE"] == out["TF_VAR_instance"] == "001"
    assert out["TF_VAR_admin_ssh_public_key"] == "ssh-ed25519 AAAATEST test"
    assert out["DSV_KNOWN_HOSTS"] == f"{home}/.config/dsv/stg02.known_hosts"
    assert out["AZURE_CONFIG_DIR"] == f"{home}/.config/dsv/az/stg02"
    # The Ansible azure_rm inventory reads the same login under these names.
    assert out["AZURE_CLIENT_ID"] == SETTINGS["ARM_CLIENT_ID"]
    assert out["AZURE_SECRET"] == SETTINGS["ARM_CLIENT_SECRET"]
    assert out["AZURE_TENANT"] == SETTINGS["ARM_TENANT_ID"]
    assert out["AZURE_SUBSCRIPTION_ID"] == SETTINGS["ARM_SUBSCRIPTION_ID"]


def test_passes_arguments_and_exit_code_through(config):
    env, _ = config
    result = dsv_env(env, "stg02", "sh", "-c", 'echo "$1"; exit 3', "sh", "two words")
    assert result.returncode == 3
    assert result.stdout == "two words\n"


def test_settings_file_others_can_read_is_refused(config):
    env, settings = config
    settings.chmod(0o644)
    result = dsv_env(env, "stg02", "true")
    assert result.returncode == 1
    assert f"chmod 600 {settings}" in result.stderr


def test_missing_values_are_named(config):
    env, settings = config
    kept = [line for line in settings.read_text().splitlines()
            if not line.startswith(("ARM_CLIENT_SECRET=", "TF_VAR_home_ip=", "DHI_TOKEN="))]
    settings.write_text("\n".join(kept) + "\n")
    result = dsv_env(env, "stg02", "true")
    assert result.returncode == 1
    assert "ARM_CLIENT_SECRET" in result.stderr
    assert "TF_VAR_home_ip" in result.stderr
    # Checked here, before Terraform changes anything, not by dsv-put-dhi-login.sh.
    assert "DHI_TOKEN" in result.stderr


@pytest.mark.parametrize("ip", ["203.0.113.7/32", "203.0.113", "home", "2001:db8::1",
                                "256.1.1.1", "203.0.113.700", "203.0.113.07"])
def test_home_ip_must_be_one_ipv4_address(config, ip):
    env, settings = config
    settings.write_text(settings.read_text() + f"TF_VAR_home_ip='{ip}'\n")
    result = dsv_env(env, "stg02", "true")
    assert result.returncode == 1
    assert "TF_VAR_home_ip" in result.stderr


def test_ssh_key_needs_its_public_half(config):
    env, _ = config
    os.remove(os.path.join(env["HOME"], "id_test.pub"))
    result = dsv_env(env, "stg02", "true")
    assert result.returncode == 1
    assert "DSV_SSH_KEY" in result.stderr


def test_env_without_a_naming_file_is_refused(config):
    env, settings = config
    settings.unlink()
    key = os.path.join(env["HOME"], "id_test")
    result = dsv_env(env | SETTINGS | {"DSV_SSH_KEY": key}, "stg99", "true")
    assert result.returncode == 1
    assert "envs/stg99/naming.conf is missing" in result.stderr


def test_ci_needs_no_settings_file(config):
    """In CI the same values come from the environment (GitHub secrets)."""
    env, settings = config
    settings.unlink()
    key = os.path.join(env["HOME"], "id_test")
    result = dsv_env(env | SETTINGS | {"DSV_SSH_KEY": key}, "stg02", "env")
    assert result.returncode == 0, result.stderr
    assert exported(result)["DSV_ENV"] == "stg02"


EXAMPLE = ROOT / "infra" / "scripts" / "dsv.env-example"


def test_example_has_only_comments_and_assignments():
    """dsv-env.sh sources the file, so any other line runs as a command."""
    for number, line in enumerate(EXAMPLE.read_text().splitlines(), 1):
        stripped = line.strip()
        assert not stripped or stripped.startswith("#") or re.match(r"[A-Za-z_]\w*=", stripped), \
            f"dsv.env-example line {number} would run as a command: {line}"


def test_filled_in_example_loads_cleanly(config):
    env, settings = config
    text = EXAMPLE.read_text()
    for name, value in SETTINGS.items():
        text = text.replace(f"{name}=''", f"{name}='{value}'")
    key = os.path.join(env["HOME"], "id_test")
    text = re.sub(r"^DSV_SSH_KEY=.*$", f"DSV_SSH_KEY='{key}'", text, flags=re.M)
    settings.write_text(text)
    result = dsv_env(env, "stg02", "true")
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""


def test_errors_never_print_secrets(config):
    env, settings = config
    settings.chmod(0o644)
    result = dsv_env(env, "stg02", "true")
    output = result.stdout + result.stderr
    assert SETTINGS["ARM_CLIENT_SECRET"] not in output
    assert SETTINGS["CLOUDFLARE_API_TOKEN"] not in output
