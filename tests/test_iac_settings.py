"""The Terraform tfvars, the Ansible inventory, and the app scripts agree."""
import re

import pytest

from helpers import ROOT

TF_ENVS = ROOT / "infra" / "terraform" / "dsv" / "envs"
INVENTORIES = ROOT / "infra" / "ansible" / "dsv" / "inventories"
ENVS = sorted(p.name for p in INVENTORIES.iterdir() if p.is_dir()) if INVENTORIES.is_dir() else []


def tfvars(env_name, stack):
    text = (TF_ENVS / env_name / f"{stack}.tfvars").read_text()
    return dict(re.findall(r'^(\w+)\s*=\s*"([^"]*)"', text, re.M))


def group_vars(env_name):
    text = (INVENTORIES / env_name / "group_vars" / "all.yml").read_text()
    return dict(re.findall(r"^(\w+):\s*(\S.*?)\s*$", text, re.M))


def test_every_terraform_env_has_an_inventory():
    assert ENVS, "no inventories yet"
    assert sorted(p.name for p in TF_ENVS.iterdir() if p.is_dir()) == ENVS


@pytest.mark.parametrize("env_name", ENVS)
def test_inventory_names_match_terraform(env_name):
    gv = group_vars(env_name)
    assert gv["dsv_env"] == env_name
    assert gv["ansible_user"] == tfvars(env_name, "20-vms")["admin_username"]
    assert gv["dsv_hostname"] == tfvars(env_name, "15-cloudflare")["hostname"]
    assert gv["dsv_key_vault"] == f"kv-dsv-{env_name}"
    assert gv["dsv_storage_account"] == f"stdsv{env_name}"


@pytest.mark.parametrize("env_name", ENVS)
def test_inventory_finds_only_this_envs_vms(env_name):
    text = (INVENTORIES / env_name / "azure_rm.yml").read_text()
    assert f"  - rg-dsv-{env_name}\n" in text
    assert f"tags.env | default('') != '{env_name}'" in text
    assert "tags.app | default('') != 'dsv'" in text
    assert "auth_source: env" in text


def test_terraform_makes_the_secrets_fetch_secrets_reads():
    main = (ROOT / "infra/terraform/dsv/10-infra/main.tf").read_text()
    made = set(re.findall(r'^\s*"(dsv-[a-z-]+)",$', main, re.M))
    script = (ROOT / "scripts/fetch-secrets.sh").read_text()
    read = set(re.findall(r"^\s*DSV_\w+=(dsv-[a-z-]+)$", script, re.M))
    # The tunnel token comes from dsv-put-tunnel-token.sh, not Terraform.
    assert made == read - {"dsv-tunnel-token"}
