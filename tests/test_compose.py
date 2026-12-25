"""Static checks of the merged Compose config (docker compose config)."""
import json
import re
from pathlib import Path

import pytest

from helpers import ROOT, host_env, run

COMPOSE_DIR = Path(__file__).resolve().parent / "compose"


def compose_config(env_file, *files, profiles=()):
    cmd = ["docker", "compose", "--project-directory", str(ROOT), "--env-file", str(env_file)]
    for name in files:
        cmd += ["-f", str(ROOT / name)]
    for profile in profiles:
        cmd += ["--profile", profile]
    cmd += ["config", "--format", "json"]
    return run(cmd, host_env())


def load(env_file, *files, profiles=()):
    result = compose_config(env_file, *files, profiles=profiles)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


# Profile services (dsv-pipeline) are left out of `config` unless their profile is on.
@pytest.fixture(scope="module")
def local():
    return load(COMPOSE_DIR / "local.env-test", "docker-compose.yml", profiles=("pipeline",))


def test_local_db_role_passwords_default_to_todays_values(local):
    env = local["services"]["dsv-db"]["environment"]
    assert env["DSV_DB_APP_PASSWORD"] == "dinesafe_app"
    assert env["DSV_DB_MIGRATOR_PASSWORD"] == "dinesafe_migrator"
    assert env["DSV_DB_GRAFANA_PASSWORD"] == "dinesafe_grafana"


def test_local_grafana_and_app_use_their_own_roles(local):
    services = local["services"]
    assert services["dsv-analytics"]["environment"]["DSV_DB_USER"] == "dinesafe_grafana"
    assert services["dsv-analytics"]["environment"]["DSV_DB_PASSWORD"] == "dinesafe_grafana"
    assert services["dsv-app"]["environment"]["DSV_DB_USER"] == "dinesafe_app"


# The postgres image used before the hardened one kept the database in 18/docker
# inside dsv-db-data. Any other volume or folder starts with an empty database.
def test_db_opens_the_data_from_before_the_hardened_image(local, vm):
    for stack in (local, vm):
        db = stack["services"]["dsv-db"]
        [data] = [v for v in db["volumes"] if v["type"] == "volume"]
        assert data["source"] == "dsv-db-data"
        assert db["environment"]["PGDATA"] == data["target"] + "/18/docker"


def test_db_gets_time_to_create_its_database(local):
    # A first start on a small VM can outlast the 25 s that the retries allow.
    assert seconds(local["services"]["dsv-db"]["healthcheck"]["start_period"]) >= 120


# Postgres always listens on 5432 inside dsv-db, so clients can't be told otherwise.
@pytest.mark.parametrize("name", ["dsv-app", "dsv-analytics", "dsv-pipeline"])
def test_db_clients_use_postgres_default_port(local, name):
    env = local["services"][name]["environment"]
    assert (env["DSV_DB_HOST"], env["DSV_DB_PORT"]) == ("dsv-db", "5432")


LONG_RUNNING = ["dsv-tunnel", "dsv-nginx", "dsv-app", "dsv-db", "dsv-analytics"]
ONE_SHOT = ["dsv-pipeline"]
VM_FILES = ("docker-compose.yml", "docker-compose.vm.yml")


@pytest.fixture(scope="module")
def vm():
    return load(COMPOSE_DIR / "vm.env-test", *VM_FILES, profiles=("pipeline",))


def test_local_stack_is_unaffected_by_the_vm_file(local):
    services = local["services"]
    assert "dsv-tunnel" not in services
    # Bound to this machine only: Grafana lets anonymous viewers edit and
    # run SQL in dev, so nothing else on the network may reach it.
    assert [(p["host_ip"], p["published"]) for p in services["dsv-nginx"]["ports"]] == [("127.0.0.1", "8080")]
    assert [(p["host_ip"], p["published"]) for p in services["dsv-analytics"]["ports"]] == [("127.0.0.1", "3000")]
    assert "build" in services["dsv-app"]
    assert "build" in services["dsv-pipeline"]


def test_vm_uses_published_images(vm):
    services = vm["services"]
    assert services["dsv-app"]["image"] == "ghcr.io/im-kenough/dsv-app:test-version@sha256:" + "a" * 64
    assert services["dsv-pipeline"]["image"] == "ghcr.io/im-kenough/dsv-pipeline:test-version@sha256:" + "b" * 64
    assert re.fullmatch(r"dhi\.io/cloudflared:[\d.]+-debian\d+@sha256:[0-9a-f]{64}", services["dsv-tunnel"]["image"])


@pytest.mark.parametrize("name", LONG_RUNNING)
def test_vm_long_running_services_restart_and_are_hardened(vm, name):
    svc = vm["services"][name]
    assert svc["restart"] == "unless-stopped"
    assert "no-new-privileges:true" in svc["security_opt"]
    assert svc["logging"] == {
        "driver": "json-file",
        "options": {"max-size": "10m", "max-file": "3"},
    }
    assert "mem_limit" in svc


@pytest.mark.parametrize("name", LONG_RUNNING + ONE_SHOT)
def test_vm_services_drop_all_capabilities(vm, name):
    assert vm["services"][name]["cap_drop"] == ["ALL"]


@pytest.mark.parametrize("name", ONE_SHOT)
def test_vm_one_shot_jobs_run_once(vm, name):
    svc = vm["services"][name]
    assert svc["restart"] == "no"
    assert "no-new-privileges:true" in svc["security_opt"]
    assert "mem_limit" in svc


def test_vm_publishes_no_ports(vm):
    for name, svc in vm["services"].items():
        assert not svc.get("ports"), name


def test_vm_networks(vm):
    networks = vm["networks"]
    assert networks["backend"]["internal"] is True
    assert not networks["edge"].get("internal")
    assert not networks["egress"].get("internal")
    assert {name: set(svc["networks"]) for name, svc in vm["services"].items()} == {
        "dsv-tunnel": {"edge"},
        "dsv-nginx": {"edge", "backend"},
        "dsv-app": {"backend"},
        "dsv-db": {"backend"},
        "dsv-analytics": {"backend"},
        "dsv-pipeline": {"egress", "backend"},
    }


def test_vm_grafana_has_a_fixed_admin_address(vm):
    backend = vm["services"]["dsv-analytics"]["networks"]["backend"]
    assert backend["ipv4_address"] == "172.30.10.30"


def test_vm_db_uses_the_repo_pg_hba(vm):
    db = vm["services"]["dsv-db"]
    assert db["command"] == ["-c", "hba_file=/etc/postgresql/pg_hba.conf"]
    # The directory, not the file: git checkout replaces the file, and a running
    # container keeps reading the old one.
    [mount] = [v for v in db["volumes"] if v["target"].startswith("/etc/postgresql")]
    assert mount["target"] == "/etc/postgresql"
    assert mount["source"].endswith("src/dsv-db")
    assert mount["read_only"] is True


@pytest.mark.parametrize("name", LONG_RUNNING + ONE_SHOT)
def test_vm_services_have_a_read_only_root(vm, name):
    svc = vm["services"][name]
    assert svc["read_only"] is True
    assert any(mount.split(":")[0] == "/tmp" for mount in svc["tmpfs"])


def test_vm_nginx_buffers_to_disk_not_memory(vm):
    # A tmpfs counts toward the 64 MiB limit, and nginx buffers big pages here.
    mounts = {v["target"]: v["type"] for v in vm["services"]["dsv-nginx"]["volumes"]}
    assert mounts["/var/lib/nginx/tmp"] == "volume"


def test_repo_files_are_mounted_read_only(vm):
    for name, svc in vm["services"].items():
        for mount in svc.get("volumes", []):
            if mount["type"] == "bind":
                assert mount.get("read_only") is True, (name, mount["target"])


# The images run as non-root users, so no service needs a capability back.
@pytest.mark.parametrize("name", LONG_RUNNING + ONE_SHOT)
def test_vm_adds_no_capabilities_back(vm, name):
    assert not vm["services"][name].get("cap_add")


def test_grafana_is_health_checked_by_nginx(local, vm):
    # The Grafana image has no shell or wget, so it can't check itself.
    for stack in (local, vm):
        assert "dsv-analytics:3000/analytics/api/health" in stack["services"]["dsv-nginx"]["healthcheck"]["test"][-1]


def test_vm_nginx_waits_for_a_grafana_restart(vm):
    # nginx is past its start_period when a deploy recreates only Grafana. The
    # 25 s of the base file failed the stg deploy on December 25, 2026.
    check = vm["services"]["dsv-nginx"]["healthcheck"]
    assert seconds(check["interval"]) * check["retries"] >= 120


def test_vm_secrets_come_from_env_not_local_defaults(vm):
    services = vm["services"]
    assert services["dsv-app"]["environment"]["DSV_DB_PASSWORD"] == "test-app-pw"
    assert services["dsv-analytics"]["environment"]["DSV_DB_USER"] == "dinesafe_grafana"
    assert services["dsv-analytics"]["environment"]["DSV_DB_PASSWORD"] == "test-grafana-pw"
    assert services["dsv-app"]["environment"]["DSV_DB_USER"] == "dinesafe_app"
    assert services["dsv-db"]["environment"]["DSV_DB_APP_PASSWORD"] == "test-app-pw"
    assert services["dsv-db"]["environment"]["DSV_DB_MIGRATOR_PASSWORD"] == "test-migrator-pw"
    assert services["dsv-db"]["environment"]["DSV_DB_GRAFANA_PASSWORD"] == "test-grafana-pw"
    assert services["dsv-tunnel"]["environment"]["TUNNEL_TOKEN"] == "test-tunnel-token"
    assert services["dsv-pipeline"]["environment"]["DSV_DB_PASSWORD"] == "test-migrator-pw"


def test_vm_grafana_settings(vm):
    env = vm["services"]["dsv-analytics"]["environment"]
    assert env["GF_SERVER_ROOT_URL"] == "https://stg.example.test/analytics/"
    assert env["GF_USERS_VIEWERS_CAN_EDIT"] == "false"
    assert env["GF_AUTH_ANONYMOUS_HIDE_VERSION"] == "true"
    assert env["GF_SECURITY_COOKIE_SECURE"] == "true"
    assert env["GF_ANALYTICS_REPORTING_ENABLED"] == "false"
    assert env["GF_ANALYTICS_CHECK_FOR_UPDATES"] == "false"
    assert env["GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES"] == "false"
    # Short admin sessions, so a rotated password locks the old ones out.
    assert env["GF_AUTH_LOGIN_MAXIMUM_LIFETIME_DURATION"] == "1d"
    assert env["GF_AUTH_LOGIN_MAXIMUM_INACTIVE_LIFETIME_DURATION"] == "1h"


def test_grafana_replaces_its_database_connections_quickly():
    # A setting left on a connection must not stay for the next visitor.
    datasource = (ROOT / "src/dsv-analytics/provisioning/datasources/datasource.yml").read_text()
    assert re.search(r"^      connMaxLifetime: 1$", datasource, re.M)


def test_vm_nginx_mounts_the_snippets(vm):
    targets = {v["target"] for v in vm["services"]["dsv-nginx"]["volumes"]}
    assert "/etc/nginx/snippets" in targets


@pytest.mark.parametrize("var", [
    "DSV_VERSION", "DSV_APP_DIGEST", "DSV_PIPELINE_DIGEST", "DSV_DB_PASSWORD", "DSV_DB_APP_PASSWORD", "DSV_DB_MIGRATOR_PASSWORD",
    "DSV_DB_GRAFANA_PASSWORD", "DSV_ANALYTICS_ADMIN_PASSWORD", "DSV_ANALYTICS_ROOT_URL", "DSV_TUNNEL_TOKEN",
])
def test_vm_refuses_to_start_without_required_values(tmp_path, var):
    lines = [
        line for line in (COMPOSE_DIR / "vm.env-test").read_text().splitlines()
        if not line.startswith(f"{var}=")
    ]
    env_file = tmp_path / "vm.env-test"
    env_file.write_text("\n".join(lines) + "\n")
    result = compose_config(env_file, *VM_FILES)
    assert result.returncode != 0
    assert var in result.stderr


def test_vm_pipeline_memory_covers_the_seed(vm):
    # A full seed peaked at 121 MiB, /tmp tmpfs included (October 15, 2026).
    assert int(vm["services"]["dsv-pipeline"]["mem_limit"]) >= 256 * 1024 * 1024


def test_vm_tunnel_serves_metrics_on_the_edge_network(vm):
    # cloudflared's metrics server, which also serves /ready, listens here.
    assert vm["services"]["dsv-tunnel"]["environment"]["TUNNEL_METRICS"] == "0.0.0.0:2000"


def test_vm_tunnel_health_comes_from_cloudflared_ready(vm):
    # The image is distroless (no shell, no wget), so the check runs the binary.
    check = vm["services"]["dsv-tunnel"]["healthcheck"]
    assert check["test"] == ["CMD", "cloudflared", "tunnel", "--metrics", "127.0.0.1:2000", "ready"]


def seconds(duration):
    # Compose prints durations like "1m30s" or "10s".
    minutes, _, rest = duration.rpartition("m")
    return int(minutes or 0) * 60 + int(rest.rstrip("s") or 0)


def test_vm_tunnel_gets_time_to_connect_before_unhealthy(vm):
    # A tunnel can take ~28 s to connect to Cloudflare.
    check = vm["services"]["dsv-tunnel"]["healthcheck"]
    grace = seconds(check["start_period"]) + seconds(check["interval"]) * check["retries"]
    assert grace >= 28


def test_pipeline_runs_only_when_asked():
    plain = load(COMPOSE_DIR / "local.env-test", "docker-compose.yml")
    assert "dsv-pipeline" not in plain["services"]


def test_pipeline_loads_as_the_migrator_with_no_mounts(local):
    svc = local["services"]["dsv-pipeline"]
    assert svc["environment"]["DSV_DB_USER"] == "dinesafe_migrator"
    assert svc["environment"]["DSV_DB_PASSWORD"] == "dinesafe_migrator"
    assert not svc.get("volumes")  # the token is mounted per run by pipeline.sh


# The .env that `fetch-secrets.sh dev` writes drives the local stack, so the
# dev passwords replace the built-in defaults everywhere they're used.
def test_dev_env_reaches_every_service(vm_repo):
    repo, env, _ = vm_repo
    result = run([repo / "scripts" / "fetch-secrets.sh", "dev"], env)
    assert result.returncode == 0, result.stderr
    services = load(repo / ".env", "docker-compose.yml")["services"]
    assert "dsv-tunnel" not in services
    db = services["dsv-db"]["environment"]
    assert db["POSTGRES_USER"] == "dsv_admin"
    assert db["POSTGRES_PASSWORD"] == "dev-db-password"
    assert db["DSV_DB_APP_PASSWORD"] == "dev-db-app-password"
    assert db["DSV_DB_MIGRATOR_PASSWORD"] == "dev-db-migrator-password"
    assert db["DSV_DB_GRAFANA_PASSWORD"] == "dev-db-grafana-password"
    assert services.get("dsv-pipeline") is None  # profile off by default
    assert services["dsv-app"]["environment"]["DSV_DB_PASSWORD"] == "dev-db-app-password"
    assert services["dsv-analytics"]["environment"]["DSV_DB_PASSWORD"] == "dev-db-grafana-password"
    grafana = services["dsv-analytics"]["environment"]
    assert grafana["GF_SECURITY_ADMIN_PASSWORD"] == "dev-analytics-admin-password"
    assert grafana["GF_SERVER_ROOT_URL"] == "http://localhost:8080/analytics/"
    piped = load(repo / ".env", "docker-compose.yml", profiles=("pipeline",))["services"]
    assert piped["dsv-pipeline"]["environment"]["DSV_DB_PASSWORD"] == "dev-db-migrator-password"
