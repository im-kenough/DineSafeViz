"""infra/make/dsv.mk, checked with make -n (prints the commands, runs nothing)."""
import subprocess

import pytest

from helpers import ROOT

# Targets that take env=; they must run the same steps for every env.
ENV_TARGETS = ["dsv-infra", "dsv-vms", "deploy-dsv-app", "destroy-dsv-vms", "destroy-dsv-infra"]


def make_n(*args):
    result = subprocess.run(["make", "-n", "--no-print-directory", "-C", str(ROOT), *args],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return result.stdout.splitlines()


def at(lines, text):
    return next(i for i, line in enumerate(lines) if text in line)


def test_dsv_infra_applies_the_stacks_then_copies_the_tunnel_token():
    out = make_n("dsv-infra", "env=stg02")
    assert (at(out, "dsv-env.sh stg02 infra/scripts/dsv-tf.sh 10-infra apply")
            < at(out, "dsv-tf.sh 15-cloudflare apply")
            < at(out, "dsv-env.sh stg02 infra/scripts/dsv-put-tunnel-token.sh"))


def test_dsv_infra_lets_the_home_ip_into_key_vault_first():
    """Review focus 2: Terraform's refresh of the secrets needs the new IP allowed."""
    out = make_n("dsv-infra", "env=stg02")
    assert (at(out, "dsv-env.sh stg02 infra/scripts/dsv-kv-allow-home-ip.sh")
            < at(out, "dsv-tf.sh 10-infra apply"))


def test_dsv_vms_builds_then_trusts_then_configures():
    out = make_n("dsv-vms", "env=stg02")
    assert (at(out, "dsv-tf.sh 20-vms apply")
            < at(out, "dsv-vm-access.sh add")
            < at(out, "-i infra/ansible/dsv/inventories/stg02/azure_rm.yml infra/ansible/dsv/playbooks/vm-setup.yml"))


def test_deploy_dsv_app_runs_the_deploy_playbook():
    out = make_n("deploy-dsv-app", "env=stg02")
    assert at(out, "dsv-env.sh stg02 infra/.venv/bin/ansible-playbook -i infra/ansible/dsv/inventories/stg02/azure_rm.yml infra/ansible/dsv/playbooks/deploy-dsv-app.yml") >= 0


def test_dsv_plan_plans_one_stack():
    out = make_n("dsv-plan", "env=stg02", "stack=20-vms")
    assert at(out, "dsv-env.sh stg02 infra/scripts/dsv-tf.sh 20-vms plan") >= 0


def test_destroy_dsv_vms_removes_local_access_after():
    out = make_n("destroy-dsv-vms", "env=stg02")
    assert at(out, "dsv-tf.sh 20-vms destroy") < at(out, "dsv-vm-access.sh remove")


def test_destroy_dsv_infra_checks_for_vms_first():
    """Review focus 4."""
    out = make_n("destroy-dsv-infra", "env=stg02")
    assert (at(out, "dsv-vm-access.sh none")
            < at(out, "dsv-tf.sh 15-cloudflare destroy")
            < at(out, "dsv-tf.sh 10-infra destroy"))


@pytest.mark.parametrize("target", ENV_TARGETS)
def test_every_env_runs_the_same_steps(target):
    stg = [line.replace("stg02", "ENV") for line in make_n(target, "env=stg02")]
    prod = [line.replace("prod01", "ENV") for line in make_n(target, "env=prod01")]
    assert stg == prod


@pytest.mark.parametrize("target", ENV_TARGETS)
def test_make_output_does_not_include_the_checkout_path(target):
    """A checkout path with an env name in it must not change the env comparison above."""
    assert not any(str(ROOT) in line for line in make_n(target, "env=stg02"))


def test_dsv_iac_e2e_runs_the_script_with_no_env():
    out = make_n("dsv-iac-e2e")
    assert at(out, "infra/scripts/iac-e2e.sh run") >= 0


def test_dsv_iac_e2e_ignores_an_env_argument():
    out = make_n("dsv-iac-e2e", "env=stg01")
    assert not any("stg01" in line for line in out)


def test_dsv_iac_e2e_clean_runs_clean():
    assert at(make_n("dsv-iac-e2e-clean"), "infra/scripts/iac-e2e.sh clean") >= 0


def test_help_lists_the_iac_e2e_targets():
    # make -n would print help's grep, not its output. help only greps, so run it.
    out = subprocess.run(["make", "-C", str(ROOT), "help"],
                         capture_output=True, text=True, timeout=60).stdout
    assert "dsv-iac-e2e\t" in out and "dsv-iac-e2e-clean\t" in out
