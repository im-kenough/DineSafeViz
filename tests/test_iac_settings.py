"""The Terraform tfvars, the Ansible inventory, and the app scripts agree."""
import re

import pytest

from helpers import ROOT, run

TF_ENVS = ROOT / "infra" / "terraform" / "dsv" / "envs"
INVENTORIES = ROOT / "infra" / "ansible" / "dsv" / "inventories"
ENVS = sorted(p.name for p in INVENTORIES.iterdir() if p.is_dir()) if INVENTORIES.is_dir() else []


def tfvars(env_name, stack):
    text = (TF_ENVS / env_name / f"{stack}.tfvars").read_text()
    return dict(re.findall(r'^(\w+)\s*=\s*"([^"]*)"', text, re.M))


def naming(env_name):
    """The env's name parts from envs/<env>/naming.conf, like {"DSV_WORKLOAD": "dsv"}."""
    text = (TF_ENVS / env_name / "naming.conf").read_text()
    return dict(re.findall(r"^(DSV_\w+)=(\S+)$", text, re.M))


def caf_name(env_name):
    """The env's CAF name stem, built like local.name in 10-infra:
    <workload>-<env>-<region_code>-<instance>, from the env's naming.conf."""
    n = naming(env_name)
    return f"{n['DSV_WORKLOAD']}-{env_name}-{n['DSV_REGION_CODE']}-{n['DSV_INSTANCE']}"


@pytest.mark.parametrize("env_name", ENVS)
def test_naming_has_every_part(env_name):
    n = naming(env_name)
    assert sorted(n) == ["DSV_INSTANCE", "DSV_LOCATION", "DSV_REGION_CODE", "DSV_WORKLOAD"]
    assert re.fullmatch(r"[a-z0-9]+", n["DSV_WORKLOAD"])
    assert re.fullmatch(r"[0-9]{3}", n["DSV_INSTANCE"])


def group_vars(env_name):
    text = (INVENTORIES / env_name / "group_vars" / "all.yml").read_text()
    return dict(re.findall(r"^(\w+):\s*(\S.*?)\s*$", text, re.M))


def test_every_terraform_env_has_an_inventory():
    assert ENVS, "no inventories yet"
    # An env is a dir with tfvars; one holding only the gitignored backend.hcl isn't yet.
    assert sorted(p.name for p in TF_ENVS.iterdir() if any(p.glob("*.tfvars"))) == ENVS


@pytest.mark.parametrize("env_name", ENVS)
def test_inventory_names_match_terraform(env_name):
    gv = group_vars(env_name)
    assert gv["dsv_env"] == env_name
    assert gv["dsv_name"] == caf_name(env_name)
    assert gv["ansible_user"] == tfvars(env_name, "20-vms")["admin_username"]
    assert gv["dsv_hostname"] == tfvars(env_name, "15-cloudflare")["hostname"]


@pytest.mark.parametrize("env_name", ENVS)
def test_inventory_finds_only_this_envs_vms(env_name):
    text = (INVENTORIES / env_name / "azure_rm.yml").read_text()
    assert f"  - rg-{caf_name(env_name)}\n" in text
    assert f"tags.env | default('') != '{env_name}'" in text
    assert "tags.app | default('') != 'dsv'" in text
    assert "auth_source: env" in text


@pytest.mark.parametrize("env_name", ENVS)
def test_infra_scripts_use_terraforms_names(env_name):
    lib = ROOT / "infra/scripts/lib.sh"
    result = run(["bash", "-c", f'source "{lib}" && dsv_name'], {"DSV_ENV": env_name} | naming(env_name))
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == caf_name(env_name)


def test_prod_key_vault_keeps_purge_protection_on():
    # modules/key-vault ignores Trivy's warning about this for every env, so
    # this test is what catches prod turning it off.
    text = (TF_ENVS / "prod01" / "10-infra.tfvars").read_text()
    assert re.search(r"^kv_purge_protection\s*=\s*true\b", text, re.M)


def test_terraform_makes_the_secrets_fetch_secrets_reads():
    main = (ROOT / "infra/terraform/dsv/10-infra/main.tf").read_text()
    made = set(re.findall(r'^\s*"(dsv-[a-z-]+)",$', main, re.M))
    script = (ROOT / "scripts/fetch-secrets.sh").read_text()
    read = set(re.findall(r"^\s*DSV_\w+=(dsv-[a-z-]+)$", script, re.M))
    # These come from dsv-put-tunnel-token.sh and dsv-put-dhi-login.sh, not Terraform.
    assert made == read - {"dsv-tunnel-token", "dsv-dhi-username", "dsv-dhi-token"}
