"""Static checks of the systemd units in deploy/systemd."""
import configparser
import os
import re
import shlex

import pytest
import yaml

from helpers import ROOT, run

UNITS = ROOT / "deploy" / "systemd"


def unit(name):
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    parser.optionxform = str
    parser.read(UNITS / name)
    return parser


def test_pipeline_service_runs_pipeline_sh_as_admin():
    svc = unit("dsv-pipeline.service")
    assert svc["Service"]["Type"] == "oneshot"
    assert svc["Service"]["User"] == "@ADMIN_USER@"
    assert svc["Service"]["ExecStart"] == "@REPO_DIR@/scripts/pipeline.sh @ENV@ run"
    assert "docker.service" in svc["Unit"]["Requires"]
    # A stalled run must end, or the timer can't start the next one.
    assert svc["Service"]["TimeoutStartSec"] == "30min"


def test_timer_runs_business_day_mornings_toronto_time():
    timer = unit("dsv-pipeline.timer")
    assert timer["Timer"]["OnCalendar"] == "Mon..Fri *-*-* 07:30:00 America/Toronto"
    assert timer["Timer"]["Persistent"] == "true"
    assert timer["Install"]["WantedBy"] == "timers.target"


def test_grafana_role_reset_runs_every_5_minutes_as_admin():
    svc = unit("dsv-grafana-role-reset.service")["Service"]
    assert svc["User"] == "@ADMIN_USER@"
    assert svc["ExecStart"] == "@REPO_DIR@/scripts/reset-grafana-role.sh"
    assert os.access(ROOT / "scripts" / "reset-grafana-role.sh", os.X_OK)
    timer = unit("dsv-grafana-role-reset.timer")
    assert timer["Timer"]["OnCalendar"] == "*:0/5"
    assert timer["Install"]["WantedBy"] == "timers.target"


def test_ansible_installs_every_unit():
    tasks = (ROOT / "infra/ansible/dsv/roles/dsv_host/tasks/main.yml").read_text()
    for path in UNITS.iterdir():
        assert path.name in tasks, path.name


def test_imds_block_drops_metadata_and_wireserver_from_containers():
    svc = unit("dsv-imds-block.service")
    start = svc["Service"]["ExecStart"]
    assert "169.254.169.254" in start and "168.63.129.16" in start
    # Only the WireServer's agent ports: older Docker sends container DNS
    # to 168.63.129.16:53 from the container's namespace.
    assert "-p tcp" in start and "80,32526" in start
    assert "DOCKER-USER" in start
    assert svc["Unit"]["PartOf"] == "docker.service"
    # Required, not wanted: Docker must not start if the rules can't be added.
    assert svc["Install"]["RequiredBy"] == "docker.service"
    assert "WantedBy" not in svc["Install"]


def test_a_changed_imds_unit_is_enabled_again():
    """enabled: true skips a unit that's already enabled, so a VM set up
    earlier would keep the old [Install] link."""
    role = ROOT / "infra" / "ansible" / "dsv" / "roles" / "dsv_host"
    tasks = yaml.safe_load((role / "tasks" / "main.yml").read_text())
    handlers = yaml.safe_load((role / "handlers" / "main.yml").read_text())
    [install] = [task for task in tasks if task.get("register") == "dsv_host_imds_unit"]
    [reenable] = [h for h in handlers if h.get("ansible.builtin.command") == "systemctl reenable dsv-imds-block.service"]
    assert reenable["name"] in install["notify"]


def test_imds_block_covers_docker_starting_and_stopping():
    svc = unit("dsv-imds-block.service")
    # Up before Docker starts any container, and never taken down.
    assert svc["Unit"]["Before"] == "docker.service"
    assert "After" not in svc["Unit"] and "Requires" not in svc["Unit"]
    assert "ExecStop" not in svc["Service"]


@pytest.mark.parametrize("failing, ok", [("nothing", True), ("169.254.169.254", False), ("168.63.129.16", False)])
def test_imds_block_fails_when_a_rule_is_not_added(tmp_path, failing, ok):
    # A fake iptables with no rules yet, that can't add the rule for $FAILING.
    fake = tmp_path / "iptables"
    fake.write_text('#!/bin/sh\necho "$*" >>"$FAKE_LOG"\ncase "$*" in *" -C "*) exit 1;; *" -I "*"$FAILING"*) exit 1;; esac\n')
    fake.chmod(0o755)
    log = tmp_path / "log"
    cmd = shlex.split(unit("dsv-imds-block.service")["Service"]["ExecStart"].replace("$$", "$"))
    result = run(cmd, {"PATH": f"{tmp_path}:{os.environ['PATH']}", "FAKE_LOG": str(log), "FAILING": failing})
    assert (result.returncode == 0) == ok
    # Docker may not have made its chain yet.
    assert "-N DOCKER-USER" in log.read_text().splitlines()[0]


def test_shell_variables_are_escaped_from_systemd():
    # systemd expands $VAR in ExecStart itself; the shell needs $$VAR.
    for name in ("dsv-imds-block.service", "dsv-pipeline.service"):
        for key in ("ExecStart", "ExecStop"):
            line = unit(name)["Service"].get(key, "")
            assert not re.search(r"\$", line.replace("$$", "")), (name, key)
