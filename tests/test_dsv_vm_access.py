"""infra/scripts/dsv-vm-access.sh with a fake az (tests/fakes)."""
import json
import os
import stat

import pytest

from helpers import ROOT, calls, run

SCRIPT = ROOT / "infra" / "scripts" / "dsv-vm-access.sh"
KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFAKEHOSTKEY"


def vms(*entries):
    return json.dumps([{"name": n, "ip": ip, "user": "dsv-vm-admin"} for n, ip in entries])


@pytest.fixture
def access_env(tmp_path, fake_env):
    env, log = fake_env
    home = tmp_path  # fake_env sets HOME to tmp_path
    env |= {
        "DSV_ENV": "stg02",
        "DSV_KNOWN_HOSTS": str(home / ".config" / "dsv" / "stg02.known_hosts"),
        "DSV_SSH_KEY": str(home / "id_test"),
        "ARM_CLIENT_ID": "app-id-1",
        "ARM_CLIENT_SECRET": "sp-secret",
        "ARM_TENANT_ID": "tenant-1",
        "ARM_SUBSCRIPTION_ID": "sub-1",
        "AZURE_CONFIG_DIR": str(home / ".config" / "dsv" / "az" / "stg02"),
        "FAKE_AZ_USER": "app-id-1",
        "FAKE_AZ_VMS": vms(("vm01-dsv-stg02", "198.51.100.10")),
    }
    return env, log, home


def access(env, *args):
    return run([SCRIPT, *args], env)


def known_hosts(home):
    return (home / ".config" / "dsv" / "stg02.known_hosts").read_text()


def ssh_config(home):
    return (home / ".ssh" / "config.d" / "dsv-stg02").read_text()


@pytest.mark.parametrize("args", [(), ("list",)])
def test_rejects_bad_arguments(access_env, args):
    env, log, _ = access_env
    assert access(env, *args).returncode == 2
    assert calls(log) == []


def test_add_writes_the_key_azure_reports_and_an_ssh_entry(access_env):
    env, _, home = access_env
    result = access(env, "add")
    assert result.returncode == 0, result.stderr
    assert known_hosts(home) == f"vm01-dsv-stg02 {KEY}\n"
    config = ssh_config(home)
    for line in [
        "Host vm01-dsv-stg02", "HostName 198.51.100.10", "User dsv-vm-admin",
        f"IdentityFile {home}/id_test", "IdentitiesOnly yes", "HostKeyAlias vm01-dsv-stg02",
        f"UserKnownHostsFile {home}/.config/dsv/stg02.known_hosts", "StrictHostKeyChecking yes",
    ]:
        assert f"  {line}\n" in config or f"{line}\n" in config
    for path in (home / ".config/dsv/stg02.known_hosts", home / ".ssh/config.d/dsv-stg02"):
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_add_asks_azure_for_this_envs_vms_and_their_keys(access_env):
    env, log, _ = access_env
    assert access(env, "add").returncode == 0
    text = log.read_text()
    assert "az vm list -d -g rg-dsv-stg02" in text
    assert "tags.app=='dsv' && tags.env=='stg02'" in text
    assert "az vm run-command invoke -g rg-dsv-stg02 -n vm01-dsv-stg02 --command-id RunShellScript" in text


def test_rebuilt_vm_replaces_old_key_and_ip(access_env):
    """Review focus 3: never keep a stale key next to the new one."""
    env, _, home = access_env
    (home / ".config" / "dsv").mkdir(parents=True)
    (home / ".config/dsv/stg02.known_hosts").write_text("vm01-dsv-stg02 ssh-ed25519 AAAAOLDKEY\n")
    (home / ".ssh" / "config.d").mkdir(parents=True)
    (home / ".ssh/config.d/dsv-stg02").write_text("Host vm01-dsv-stg02\n  HostName 192.0.2.1\n")
    assert access(env, "add").returncode == 0
    assert "OLDKEY" not in known_hosts(home)
    assert "192.0.2.1" not in ssh_config(home)


def test_one_entry_per_vm(access_env):
    env, _, home = access_env
    two = vms(("vm01-dsv-stg02", "198.51.100.10"), ("vm02-dsv-stg02", "198.51.100.11"))
    assert access(env | {"FAKE_AZ_VMS": two}, "add").returncode == 0
    assert len(known_hosts(home).splitlines()) == 2
    assert "Host vm02-dsv-stg02" in ssh_config(home)


def test_answer_without_a_key_leaves_files_alone(access_env):
    env, _, home = access_env
    (home / ".config" / "dsv").mkdir(parents=True)
    (home / ".config/dsv/stg02.known_hosts").write_text("keep\n")
    result = access(env | {"FAKE_AZ_HOST_KEY": ""}, "add")
    assert result.returncode == 1
    assert "host key" in result.stderr
    assert known_hosts(home) == "keep\n"


def test_add_with_no_vms_says_what_to_run(access_env):
    env, _, _ = access_env
    result = access(env | {"FAKE_AZ_VMS": "[]"}, "add")
    assert result.returncode == 1
    assert "make dsv-vms env=stg02" in result.stderr


def test_add_reminds_you_to_include_the_config_dir(access_env):
    env, _, home = access_env
    result = access(env, "add")
    assert "Include ~/.ssh/config.d/*" in result.stderr
    (home / ".ssh" / "config").write_text("Include ~/.ssh/config.d/*\n\nHost other\n")
    assert "Include" not in access(env, "add").stderr
    # ssh reads a relative Include from ~/.ssh, and keywords in any case.
    (home / ".ssh" / "config").write_text("include config.d/*\n")
    assert "Include" not in access(env, "add").stderr


def test_remove_deletes_both_files_without_azure(access_env):
    env, log, home = access_env
    assert access(env, "add").returncode == 0
    log.write_text("")
    assert access(env, "remove").returncode == 0
    assert not (home / ".config/dsv/stg02.known_hosts").exists()
    assert not (home / ".ssh/config.d/dsv-stg02").exists()
    assert access(env, "remove").returncode == 0  # nothing to remove is fine
    assert calls(log) == []


def test_none_fails_while_vms_exist(access_env):
    """Review focus 4: destroy-dsv-infra must stop before destroying anything."""
    env, _, _ = access_env
    result = access(env, "none")
    assert result.returncode == 1
    assert "make destroy-dsv-vms env=stg02" in result.stderr


def test_none_stops_when_azure_cant_say_whether_the_rg_exists(access_env):
    env, _, _ = access_env
    result = access(env | {"FAKE_AZ_FAIL": "group exists"}, "none")
    assert result.returncode == 1
    assert "rg-dsv-stg02" in result.stderr


def test_none_passes_without_vms_or_without_the_rg(access_env):
    env, log, _ = access_env
    assert access(env | {"FAKE_AZ_VMS": "[]"}, "none").returncode == 0
    log.write_text("")
    assert access(env | {"FAKE_AZ_GROUP_EXISTS": "false"}, "none").returncode == 0
    assert not any(x.startswith("az vm list") for x in calls(log))


def test_add_signs_out_and_leaves_no_temp_files(access_env):
    env, log, home = access_env
    assert access(env, "add").returncode == 0
    assert calls(log)[-1] == "az logout"
    left = [p.name for p in (home / ".config" / "dsv").iterdir()] + [p.name for p in (home / ".ssh" / "config.d").iterdir()]
    assert sorted(left) == ["az", "dsv-stg02", "stg02.known_hosts"]


@pytest.mark.parametrize("ip", ["", None])
def test_vm_without_a_public_ip_is_refused(access_env, ip):
    env, _, home = access_env
    result = access(env | {"FAKE_AZ_VMS": vms(("vm01-dsv-stg02", ip))}, "add")
    assert result.returncode == 1
    assert "vm01-dsv-stg02 has no public IP" in result.stderr
    assert not (home / ".ssh" / "config.d" / "dsv-stg02").exists()


def test_add_needs_the_ssh_key(access_env):
    env, log, _ = access_env
    del env["DSV_SSH_KEY"]
    result = access(env, "add")
    assert result.returncode == 1
    assert "dsv-env.sh" in result.stderr
    assert not any(line.startswith("az vm") for line in calls(log))
