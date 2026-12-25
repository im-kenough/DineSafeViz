"""scripts/piv.sh with the fake commands in tests/fakes and a stand-in for the
browser-test venv's python, so nothing reaches Azure, a VM or a real site."""
import json
import re
from datetime import datetime, timedelta, timezone

import pytest

from helpers import ROOT, SECRETS, calls, ran, run, write_fake_venv_python
from test_dsv_env import SETTINGS

BROWSER_FILES = sorted(p.stem for p in (ROOT / "tests" / "e2e").glob("test_*.py"))
HOSTS = {
    "stg01": "stg01.dinesafeviz.com",
    "stg02": "stg02.dinesafeviz.com",
    "prod01": "dinesafeviz.com",
}

VM_ENVS = list(HOSTS)
VM_IP = "198.51.100.4"
SERVICES = ["dsv-tunnel", "dsv-nginx", "dsv-app", "dsv-db", "dsv-analytics"]
DSV_REF = re.search(
    r"^dsv_ref: (\S+)$",
    (ROOT / "infra/ansible/dsv/inventories/prod01/group_vars/all.yml").read_text(), re.M)[1]
STG_VERSION = "sha-e2aff13"
# The rows that need SSH, by the start of their text.
SSH_ROWS = [
    *SERVICES, "out of memory", "version", "disk", "inspections", "load_log", "dsv-pipeline.timer",
    "last pipeline run", "dsv-imds-block.service", "dsv-grafana-role-reset.timer", "unit files",
    "IMDS from a container", "published ports",
]
UNITS = sorted(p.name for p in (ROOT / "deploy" / "systemd").iterdir())

# Acts like pytest when test_search.py has a failed test, and one that only
# errored in teardown. The other files pass.
FAILING_PYTHON = """#!/usr/bin/env bash
echo "python $*" >> "$FAKE_LOG"
[[ $* == *test_search.py* ]] || exit 0
echo "ERROR    root:app.py:12 a captured log line"
echo "FAILED tests/e2e/test_search.py::test_paging[chromium] - AssertionError: no rows"
echo "ERROR tests/e2e/test_search.py::test_paging[chromium] - AssertionError: HTTP 500"
echo "ERROR tests/e2e/test_search.py::test_map[chromium] - AssertionError: HTTP 502"
exit 1
"""


@pytest.fixture
def piv(tmp_path, fake_env):
    """Runs piv.sh against healthy envs, with the browser-test venv installed.
    Returns (run_piv, env, log, venv)."""
    env, log = fake_env
    env |= {"FAKE_AZ_SP_SECRET": SETTINGS["ARM_CLIENT_SECRET"], "FAKE_PS_JSON": compose_ps()}
    key = tmp_path / "id_test"
    key.write_text("PRIVATE\n")
    (tmp_path / "id_test.pub").write_text("ssh-ed25519 AAAATEST test\n")
    config_dir = tmp_path / ".config" / "dsv"
    ssh_dir = tmp_path / ".ssh" / "config.d"
    config_dir.mkdir(parents=True)
    ssh_dir.mkdir(parents=True)
    for name in VM_ENVS:
        settings_file = config_dir / f"{name}.env"
        settings_file.write_text(
            "".join(f"{k}='{v}'\n" for k, v in SETTINGS.items()) + f"DSV_SSH_KEY='{key}'\n")
        settings_file.chmod(0o600)
        (ssh_dir / f"dsv-{name}").write_text(f"\nHost vm-dsv-{name}-cac-001\n  HostName {VM_IP}\n")
    # The VM's checkout: the fake ssh runs commands in this home dir.
    (tmp_path / "DineSafeViz").mkdir()
    venv = tmp_path / ".cache" / "dsv-e2e" / "venv"
    write_fake_venv_python(venv)
    (venv / ".installed").touch()

    def run_piv(*args, version=None, **settings):
        if version is None:
            version = DSV_REF.removeprefix("v") if args == ("prod01",) else STG_VERSION
        secrets = "".join(f"{name}='{value}'\n" for name, value in SECRETS.items())
        (tmp_path / "DineSafeViz" / ".env").write_text(f"{secrets}DSV_VERSION={version}\n")
        settings.setdefault("FAKE_APP_IMAGE", app_image(version))
        vm = {"FAKE_ENV_NAME": args[0] if args else "", "FAKE_UNITS": str(ROOT / "deploy" / "systemd")}
        return run([ROOT / "scripts" / "piv.sh", *args], env | vm | settings)

    return run_piv, env, log, venv


def app_image(version):
    """The app container's image, as docker inspect prints it."""
    return f"ghcr.io/im-kenough/dsv-app:{version}@sha256:{'a' * 64}"


def compose_ps(missing=(), **states):
    """What docker compose ps prints, one JSON object per line. states maps a
    service (with _ for -) to its (State, Health)."""
    healthy = {name: ("running", "" if name == "dsv-analytics" else "healthy") for name in SERVICES}
    healthy |= {name.replace("_", "-"): state for name, state in states.items()}
    return "\n".join(
        json.dumps({"Service": name, "State": state, "Health": health})
        for name, (state, health) in healthy.items() if name not in missing)


def rows(result):
    """(group, result, text) for each row printed."""
    found = re.findall(r"^(\S+) +(PASS|FAIL|SKIP) +(.*)$", result.stdout, re.M)
    return [row for row in found if row[0] != "result:"]


def row(result, text):
    """The one row whose text starts with text."""
    [match] = [r for r in rows(result) if r[2].startswith(text)]
    return match


def in_group(result, *groups):
    return [r for r in rows(result) if r[0] in groups]


def failed(result):
    return [r[2] for r in rows(result) if r[1] == "FAIL"]


def curl_urls(log):
    return [line.split()[-1] for line in calls(log) if line.startswith("curl ")]


def expires_in(**delta):
    return (datetime.now(timezone.utc) + timedelta(**delta)).strftime("%b %d %H:%M:%S %Y GMT")


# ---- Arguments and addresses ---------------------------------------------------

@pytest.mark.parametrize("args", [(), ("stg01", "prod01"), ("stg",), ("prod",), ("stg03",), ("",)])
def test_rejects_bad_arguments(piv, args):
    run_piv, _, log, _ = piv
    result = run_piv(*args)
    assert result.returncode == 2
    assert "usage" in result.stderr
    assert calls(log) == []


@pytest.mark.parametrize("env_name, url", [
    ("dev", "http://localhost:8080"), *((name, f"https://{host}") for name, host in HOSTS.items()),
])
def test_checks_the_envs_own_site(piv, env_name, url):
    run_piv, _, log, _ = piv
    result = run_piv(env_name)
    assert result.returncode == 0, result.stdout + result.stderr
    site_urls = [u for u in curl_urls(log) if not u.startswith("https://www.")]
    assert f"{url}/healthz" in site_urls
    assert all(u.startswith(f"{url}/") for u in site_urls)
    pytest_calls = [line for line in calls(log) if line.startswith("python ")]
    assert pytest_calls
    assert all(f"[url={url}]" in line for line in pytest_calls)


def test_every_request_is_a_get_with_a_time_limit_and_certificate_checks(piv):
    run_piv, _, log, _ = piv
    run_piv("prod01")
    requests = [line.split() for line in calls(log) if line.startswith("curl ")]
    assert requests
    for args in requests:
        assert args[1] == "-q"  # must come first, or curl still reads ~/.curlrc
        assert "--max-time" in args
        assert not {"-k", "--insecure", "-X", "-d", "--data"} & set(args)


# ---- dev -----------------------------------------------------------------------

def test_dev_checks_local_docker_and_skips_what_needs_a_vm(piv):
    run_piv, _, log, _ = piv
    result = run_piv("dev")
    assert result.returncode == 0, result.stdout + result.stderr
    assert not ran(calls(log), "az ")
    assert not ran(calls(log), "ssh ")
    assert not ran(calls(log), "systemctl ")
    assert {r[1] for r in in_group(result, "azure", "safe")} == {"SKIP"}
    vm_only = ["dsv-tunnel", "version", "dsv-pipeline.timer", "last pipeline run"]
    assert all("dev has no VM" in row(result, text)[2] for text in vm_only)
    passed = ["dsv-nginx", "dsv-app", "dsv-db", "dsv-analytics", "out of memory", "disk", "inspections", "load_log"]
    assert {row(result, text)[1] for text in passed} == {"PASS"}


@pytest.mark.parametrize("env_name", ["dev", "stg01"])
def test_groups_run_in_order(piv, env_name):
    run_piv, *_ = piv
    groups = [r[0] for r in rows(run_piv(env_name))]
    assert list(dict.fromkeys(groups)) == ["azure", "app", "data", "safe", "site", "browser"]
    assert groups == sorted(groups, key=["azure", "app", "data", "safe", "site", "browser"].index)


# ---- Azure checks ----------------------------------------------------------------

@pytest.mark.parametrize("env_name", VM_ENVS)
def test_azure_rows_pass_and_use_the_envs_names(piv, env_name):
    run_piv, _, log, _ = piv
    result = run_piv(env_name)
    azure = in_group(result, "azure")
    assert len(azure) == 5
    assert {r[1] for r in azure} == {"PASS"}
    az_calls = "\n".join(line for line in calls(log) if line.startswith("az "))
    for name in [f"rg-dsv-{env_name}-cac-001", f"vm-dsv-{env_name}-cac-001",
                 f"kv-dsv-{env_name}-cac-001", f"stdsv{env_name}cac001"]:
        assert name in az_calls


@pytest.mark.parametrize("setting, value, text", [
    ("FAKE_AZ_POWER", "VM starting", "VM power"),
    ("FAKE_AZ_VM_STATE", "Failed", "VM provisioning"),
    ("FAKE_AZ_HEALTH", "Degraded", "Resource Health"),
    ("FAKE_AZ_KV_STATE", "Updating", "Key Vault"),
    ("FAKE_AZ_STORAGE_STATE", "Creating", "storage account"),
])
def test_an_unhealthy_azure_value_fails_its_row(piv, setting, value, text):
    run_piv, *_ = piv
    result = run_piv("stg01", **{setting: value})
    assert failed(result) == [row(result, text)[2]]
    assert value in row(result, text)[2]
    assert result.returncode == 1


def test_missing_settings_fail_only_the_azure_rows(piv, tmp_path):
    run_piv, *_ = piv
    (tmp_path / ".config" / "dsv" / "stg01.env").write_text("ARM_TENANT_ID=x\n")
    result = run_piv("stg01")
    assert all(r[1] == "FAIL" and "missing" in r[2] and "ARM_CLIENT_ID" in r[2]
               for r in in_group(result, "azure"))
    assert str(tmp_path) not in "".join(failed(result))
    assert {r[1] for r in in_group(result, "app", "data", "safe", "site", "browser")} == {"PASS"}


@pytest.mark.parametrize("step, reason", [
    ("login", "az login"), ("account set", "can't select subscription <id>"),
])
def test_a_failed_az_login_fails_only_the_azure_rows(piv, step, reason):
    run_piv, *_ = piv
    result = run_piv("stg01", FAKE_AZ_FAIL=step)
    assert all(r[1] == "FAIL" and reason in r[2] for r in in_group(result, "azure"))
    assert SETTINGS["ARM_SUBSCRIPTION_ID"] not in result.stdout
    assert {r[1] for r in in_group(result, "app", "data", "safe", "site", "browser")} == {"PASS"}


def test_unreadable_resource_health_fails_only_its_row(piv):
    run_piv, *_ = piv
    result = run_piv("stg01", FAKE_AZ_FAIL="rest")
    assert failed(result) == [row(result, "Resource Health")[2]]
    assert "can't read it" in failed(result)[0]


@pytest.mark.parametrize("power", ["VM deallocated", "VM deallocating", "VM stopped", "VM stopping"])
def test_vm_off(piv, power):
    run_piv, _, log, _ = piv
    result = run_piv("stg01", FAKE_AZ_POWER=power)
    assert row(result, "VM power")[1:] == ("FAIL", f"VM power: VM is off ({power})")
    for text in ["ssh", *SSH_ROWS]:
        assert row(result, text)[1] == "FAIL"
        assert "VM is off" in row(result, text)[2]
    assert not ran(calls(log), "ssh ")
    assert not any("start" in line.split() for line in calls(log))
    assert {r[1] for r in in_group(result, "site", "browser")} == {"PASS"}


# ---- SSH -------------------------------------------------------------------------

def test_ssh_refused(piv):
    run_piv, _, log, _ = piv
    result = run_piv("stg01", FAKE_SSH_REFUSED="1")
    assert row(result, "ssh")[1] == "FAIL"
    assert "home IP" in row(result, "ssh")[2]
    for text in SSH_ROWS:
        assert row(result, text)[1] == "FAIL"
        assert "not run" in row(result, text)[2]
    assert VM_IP not in result.stdout
    assert len([line for line in calls(log) if line.startswith("ssh ")]) == 1


def test_no_ssh_entry(piv, tmp_path):
    run_piv, _, log, _ = piv
    (tmp_path / ".ssh" / "config.d" / "dsv-stg01").unlink()
    result = run_piv("stg01")
    assert "make dsv-vms env=stg01" in row(result, "ssh")[2]
    assert all(row(result, text)[1] == "FAIL" and "not run" in row(result, text)[2] for text in SSH_ROWS)
    assert not ran(calls(log), "ssh ")


# ---- App checks --------------------------------------------------------------------

@pytest.mark.parametrize("env_name", ["dev", "stg01"])
@pytest.mark.parametrize("ps_json, shown", [
    (compose_ps(missing=["dsv-app"]), "no container"),
    (compose_ps(dsv_app=("exited", "")), "exited"),
    (compose_ps(dsv_app=("restarting", "")), "restarting"),
    (compose_ps(dsv_app=("running", "unhealthy")), "unhealthy"),
    (compose_ps(dsv_app=("running", "starting")), "starting"),
], ids=["missing", "exited", "restarting", "unhealthy", "starting"])
def test_a_broken_service_fails_its_row(piv, env_name, ps_json, shown):
    run_piv, *_ = piv
    result = run_piv(env_name, FAKE_PS_JSON=ps_json)
    assert failed(result) == [row(result, "dsv-app")[2]]
    assert shown in failed(result)[0]


def test_out_of_memory_names_the_container(piv):
    run_piv, *_ = piv
    result = run_piv("stg01", FAKE_OOM="/dsv-dsv-app-1 true\n/dsv-dsv-db-1 false")
    assert failed(result) == [row(result, "out of memory")[2]]
    assert "dsv-dsv-app-1" in failed(result)[0]
    assert "dsv-dsv-db-1" not in failed(result)[0]


def test_prod_version_must_match_dsv_ref(piv):
    run_piv, *_ = piv
    assert row(run_piv("prod01"), "version")[1] == "PASS"
    for wrong in ["0.0.1", ""]:
        result = run_piv("prod01", version=wrong)
        assert row(result, "version")[1] == "FAIL"
        assert (wrong or "none") in row(result, "version")[2]
        assert DSV_REF in row(result, "version")[2]


def test_version_is_the_running_one_not_the_one_in_env_file(piv):
    # A deploy that can't pull the new images leaves the new version in .env.
    run_piv, *_ = piv
    result = run_piv("prod01", FAKE_APP_IMAGE=app_image("0.0.1"))
    assert failed(result) == [row(result, "version")[2]]
    assert "0.0.1" in row(result, "version")[2]


@pytest.mark.parametrize("settings, expected, shown", [
    ({}, "PASS", "the newest"),
    ({"FAKE_GIT_BEHIND": "3"}, "PASS", "not the newest"),
    ({"FAKE_GIT_NOT_ON_MAIN": "1"}, "FAIL", "isn't a commit on origin/main"),
    ({"FAKE_GIT_FETCH_FAIL": "1"}, "FAIL", "can't check"),
    ({"version": "0.9.0"}, "FAIL", "0.9.0"),
    ({"version": ""}, "FAIL", "none"),
])
def test_stg_version_must_be_on_main(piv, settings, expected, shown):
    run_piv, _, log, _ = piv
    _, outcome, text = row(run_piv("stg01", **settings), "version")
    assert outcome == expected
    assert shown in text
    git_calls = [line.split()[1] for line in calls(log) if line.startswith("git ")]
    assert git_calls == [] or git_calls[0] == "fetch"


@pytest.mark.parametrize("used, expected", [("90", "PASS"), ("91", "FAIL"), ("-", "FAIL")])
def test_disk_needs_10_percent_free(piv, used, expected):
    run_piv, *_ = piv
    assert row(run_piv("stg01", FAKE_DISK_USED=used), "disk")[1] == expected


# ---- Data checks -------------------------------------------------------------------

@pytest.mark.parametrize("env_name", ["dev", "stg01"])
def test_data_rows(piv, env_name):
    run_piv, *_ = piv
    assert "2026-12-21" in row(run_piv(env_name), "load_log")[2]
    assert failed(run_piv(env_name, FAKE_DB_HAS_ROWS="f")) == ["inspections: no rows"]
    assert failed(run_piv(env_name, FAKE_DB_LOADED_AT="")) == ["load_log: no loads"]
    down = failed(run_piv(env_name, FAKE_DB_DOWN="1"))
    assert [text.split(":")[0] for text in down] == ["inspections", "load_log"]


@pytest.mark.parametrize("unit", ["dsv-pipeline.timer", "dsv-imds-block.service", "dsv-grafana-role-reset.timer"])
def test_an_inactive_unit_fails(piv, unit):
    run_piv, *_ = piv
    assert failed(run_piv("stg01", FAKE_INACTIVE_UNIT=unit)) == [f"{unit}: inactive"]


# Only make dsv-vms installs the units, so a deploy can leave an old one behind.
@pytest.mark.parametrize("unit", UNITS)
def test_a_unit_that_differs_from_the_repo_fails(piv, unit):
    run_piv, *_ = piv
    assert failed(run_piv("stg01", FAKE_OLD_UNIT=unit)) == [
        f"unit files: not the ones in this checkout: {unit}. Run make dsv-vms env=stg01"]


@pytest.mark.parametrize("loaded, active, result, started, expected, shown", [
    ("loaded", "inactive", "success", "Mon 2026-12-21 07:34:10 EST", "PASS", "2026-12-21"),
    ("loaded", "failed", "exit-code", "Mon 2026-12-21 07:34:10 EST", "FAIL", "exit-code"),
    ("loaded", "failed", "timeout", "", "FAIL", "timeout"),
    ("loaded", "activating", "success", "Mon 2026-12-21 07:34:10 EST", "PASS", "running now"),
    ("loaded", "inactive", "success", "", "PASS", "hasn't run since the VM started"),
    ("not-found", "inactive", "success", "", "FAIL", "not-found"),
])
def test_last_pipeline_run(piv, loaded, active, result, started, expected, shown):
    run_piv, *_ = piv
    show = f"LoadState={loaded}\nActiveState={active}\nResult={result}\nExecMainStartTimestamp={started}"
    _, outcome, text = row(run_piv("stg01", FAKE_SYSTEMCTL_SHOW=show), "last pipeline run")
    assert outcome == expected
    assert shown in text


# ---- Safety checks -----------------------------------------------------------------

@pytest.mark.parametrize("settings, expected, shown", [
    ({}, "PASS", "blocked"),
    ({"FAKE_IMDS_ANSWER": "wget exit 0"}, "FAIL", "reachable"),
    ({"FAKE_IMDS_ANSWER": "wget: server returned error: HTTP/1.1 400 Bad Request\nwget exit 1"}, "FAIL", "reachable"),
    ({"FAKE_IMDS_ANSWER": "sh: wget: not found\nwget exit 127"}, "FAIL", "not tested"),
    ({"FAKE_NGINX_DOWN": "1"}, "FAIL", "not tested"),
    ({"FAKE_SSH_DROP": "169.254.169.254"}, "FAIL", "not tested"),
])
def test_imds_must_be_blocked(piv, settings, expected, shown):
    run_piv, *_ = piv
    result = run_piv("stg01", **settings)
    assert row(result, "IMDS")[1] == expected
    assert shown in row(result, "IMDS")[2]
    assert len(failed(result)) == (expected == "FAIL")


def test_published_ports_are_named(piv):
    run_piv, *_ = piv
    assert row(run_piv("stg01"), "published ports")[1] == "PASS"
    result = run_piv("stg01", FAKE_PORTS="web-1 0.0.0.0:80->80/tcp, [::]:80->80/tcp\ndsv-dsv-nginx-1 80/tcp\ndb-1 ")
    assert failed(result) == ["published ports: web-1"]


# ---- Read-only and private ---------------------------------------------------------

READ_ONLY = [
    r"az (login --service-principal|account set|account show|logout)\b",
    r"az (vm get-instance-view|keyvault show|storage account show|rest --method get) ",
    r"docker (compose ps|inspect -f|ps --format) ",
    r"docker compose exec -T dsv-db sh -c .*psql ",
    r"docker compose exec -T dsv-nginx sh -c *$",  # the wget line follows
    r"systemctl (is-active|show|cat) ",
    r"ssh -F ",
]


@pytest.mark.parametrize("env_name", ["stg01", "prod01"])
def test_a_full_run_only_reads_and_shows_no_secrets(piv, tmp_path, env_name):
    run_piv, _, log, _ = piv
    result = run_piv(env_name)
    assert result.returncode == 0, result.stdout + result.stderr
    commands = [line for line in calls(log) if re.match(r"(az|ssh|docker|systemctl) ", line)]
    assert {line.split()[0] for line in commands} == {"az", "ssh", "docker", "systemctl"}
    for line in commands:
        assert any(re.match(pattern, line) for pattern in READ_ONLY), line
    sql = [line for line in calls(log) if line.startswith("psql stdin: ")]
    assert len(sql) == 2
    assert all(line.startswith("psql stdin: SELECT ") for line in sql)

    logs = [p for p in (tmp_path / ".cache" / "dsv-piv").rglob("*") if p.is_file()]
    seen = result.stdout + result.stderr + log.read_text() + "".join(p.read_text() for p in logs)
    secrets = [SETTINGS[k] for k in ("ARM_CLIENT_SECRET", "CLOUDFLARE_API_TOKEN", "DHI_TOKEN")]
    for value in [*secrets, *SECRETS.values()]:
        assert value not in seen
    assert "[has the Azure secret]" not in seen


def test_ssh_checks_the_host_key_and_never_waits(piv, tmp_path):
    run_piv, _, log, _ = piv
    run_piv("stg01")
    ssh_calls = [line for line in calls(log) if line.startswith("ssh ")]
    assert ssh_calls
    for line in ssh_calls:
        assert line.startswith(f"ssh -F {tmp_path}/.ssh/config.d/dsv-stg01 ")
        assert "BatchMode=yes" in line and "ConnectTimeout=" in line
        assert "StrictHostKeyChecking" not in line


# ---- Site checks -----------------------------------------------------------------

@pytest.mark.parametrize("settings, expected", [
    ({"FAKE_CERT_EXPIRES": expires_in(days=14, hours=1)}, "PASS"),
    ({"FAKE_CERT_EXPIRES": expires_in(days=14, minutes=-5)}, "FAIL"),
    ({"FAKE_CERT_EXPIRES": ""}, "FAIL"),
    ({"FAKE_CERT_EXPIRES": "not a date"}, "FAIL"),
    ({"FAKE_CERT_INVALID": "1"}, "FAIL"),
])
def test_certificate(piv, settings, expected):
    run_piv, *_ = piv
    result = run_piv("stg01", **settings)
    assert row(result, "certificate")[1] == expected
    assert result.returncode == (expected == "FAIL")


def test_dev_skips_the_https_and_vm_checks(piv):
    run_piv, _, log, _ = piv
    result = run_piv("dev")
    assert row(result, "certificate")[1] == "SKIP"
    assert row(result, "/analytics/login")[1] == "SKIP"
    assert not any("/analytics/login" in url for url in curl_urls(log))
    assert result.returncode == 0


@pytest.mark.parametrize("setting, path", [("FAKE_HEALTHZ", "/healthz"), ("FAKE_READYZ", "/readyz")])
@pytest.mark.parametrize("answer, shown", [("503", "503"), ("204", "204"), ("down", "no answer")])
def test_health_paths_fail_unless_200(piv, setting, path, answer, shown):
    run_piv, *_ = piv
    result = run_piv("stg01", **{setting: answer})
    _, outcome, text = row(result, path)
    assert outcome == "FAIL"
    assert shown in text
    assert result.returncode == 1


@pytest.mark.parametrize("answer, expected", [
    ("301 https://dinesafeviz.com/", "PASS"),
    ("302 https://dinesafeviz.com/", "FAIL"),
    ("301 https://example.com/", "FAIL"),
    ("200", "FAIL"),
    ("down", "FAIL"),
])
def test_prod_www_redirect(piv, answer, expected):
    run_piv, _, log, _ = piv
    result = run_piv("prod01", FAKE_WWW=answer)
    assert row(result, "www redirect")[1] == expected
    assert "https://www.dinesafeviz.com/" in curl_urls(log)


@pytest.mark.parametrize("env_name", ["dev", "stg01", "stg02"])
def test_only_prod_checks_www(piv, env_name):
    run_piv, _, log, _ = piv
    result = run_piv(env_name)
    assert not any("www" in text for _, _, text in rows(result))
    assert not any("www." in url for url in curl_urls(log))


@pytest.mark.parametrize("answer, expected", [("404", "PASS"), ("200", "FAIL"), ("down", "FAIL")])
def test_grafana_login_must_be_404(piv, answer, expected):
    run_piv, *_ = piv
    assert row(run_piv("stg01", FAKE_LOGIN=answer), "/analytics/login")[1] == expected


# ---- Browser tests ---------------------------------------------------------------

def test_runs_every_browser_test_file_once_unfiltered(piv):
    run_piv, _, log, _ = piv
    result = run_piv("stg01")
    pytest_calls = [line for line in calls(log) if line.startswith("python ")]
    assert [re.search(r"tests/e2e/(\w+)\.py", line)[1] for line in pytest_calls] == BROWSER_FILES
    assert not any(" -k" in line for line in pytest_calls)
    assert [(r[1], r[2]) for r in rows(result) if r[0] == "browser"] == [("PASS", n) for n in BROWSER_FILES]
    # Each file has its own artifacts dir, so same-named tests don't collide.
    artifacts = {re.search(r"\[artifacts=(.*?)\]", line)[1] for line in pytest_calls}
    assert len(artifacts) == len(BROWSER_FILES)
    assert not ran(calls(log), "make ")


def test_a_failed_browser_row_names_its_failed_tests(piv):
    run_piv, _, _, venv = piv
    (venv / "bin" / "python").write_text(FAILING_PYTHON)
    result = run_piv("stg01")
    assert row(result, "test_search")[1:] == ("FAIL", "test_search: test_map[chromium] test_paging[chromium]")
    assert [r[2] for r in rows(result) if r[1] == "FAIL"] == [row(result, "test_search")[2]]
    assert result.returncode == 1


def test_installs_the_browser_tools_when_missing(piv):
    run_piv, _, log, venv = piv
    (venv / ".installed").unlink()
    result = run_piv("stg01")
    lines = calls(log)
    install = next(i for i, line in enumerate(lines) if line.startswith(f"make {venv}/.installed "))
    assert install < next(i for i, line in enumerate(lines) if line.startswith("python "))
    assert result.returncode == 0


def test_a_failed_install_fails_the_browser_rows(piv):
    run_piv, _, log, venv = piv
    (venv / ".installed").unlink()
    result = run_piv("stg01", FAKE_MAKE_FAIL=f"{venv}/.installed")
    browser = [r for r in rows(result) if r[0] == "browser"]
    assert len(browser) == len(BROWSER_FILES)
    assert all(r[1] == "FAIL" and "install" in r[2] for r in browser)
    assert not ran(calls(log), "python ")
    assert "result: FAIL" in result.stdout
    assert result.returncode == 1


@pytest.mark.parametrize("answer", ["502", "down"])
def test_browser_tests_are_not_started_when_the_site_is_down(piv, answer):
    run_piv, _, log, _ = piv
    result = run_piv("stg01", FAKE_HEALTHZ=answer)
    browser = [r for r in rows(result) if r[0] == "browser"]
    assert len(browser) == len(BROWSER_FILES)
    assert all(r[1] == "FAIL" and "/healthz" in r[2] for r in browser)
    assert not ran(calls(log), "python ")


# ---- Summary and logs ------------------------------------------------------------

def test_every_row_prints_when_everything_fails(piv):
    run_piv, *_ = piv
    healthy = run_piv("prod01")
    broken = run_piv("prod01", FAKE_CERT_INVALID="1", FAKE_AZ_FAIL="login", FAKE_SSH_REFUSED="1")
    assert healthy.returncode == 0
    assert {r[1] for r in rows(healthy)} == {"PASS"}
    assert broken.returncode == 1
    assert {r[1] for r in rows(broken)} == {"FAIL"}
    assert len(rows(broken)) == len(rows(healthy))
    assert "result: FAIL" in broken.stdout


def test_saves_the_summary_and_each_checks_output(piv, tmp_path):
    run_piv, _, log, _ = piv
    result = run_piv("prod01")
    [log_dir] = (tmp_path / ".cache" / "dsv-piv" / "prod01").iterdir()
    assert re.fullmatch(r"\d{8}T\d{6}Z", log_dir.name)
    assert str(log_dir) in result.stdout
    summary = (log_dir / "summary.txt").read_text()
    assert summary in result.stdout
    assert "result: PASS" in summary
    names = {p.stem for p in log_dir.glob("*.log")}
    assert names == {
        "azure", "ssh", "services", "out-of-memory", "version", "disk", "inspections", "load_log",
        "dsv-pipeline.timer", "last-run", "dsv-imds-block.service", "dsv-grafana-role-reset.timer",
        *(f"{unit}.file" for unit in UNITS), "imds", "ports",
        "certificate", "healthz", "readyz", "www-redirect", "analytics-login", *BROWSER_FILES,
    }
    assert f"[artifacts={log_dir}/browser/{BROWSER_FILES[0]}]" in log.read_text()
