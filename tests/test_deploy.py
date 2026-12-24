"""scripts/deploy.sh with fake git, docker, and curl (tests/fakes)."""
import os
import shutil
import signal
import subprocess
import time

import pytest

from helpers import MIGRATE, ROOT, calls, first, ran, run, write_settings

SHA = "e2aff1360330a2706f3ddf7562d0b739c073064d"  # tests/fakes/git prints this
TAG = f"sha-{SHA[:7]}"
SECOND_SHA = "26a027fcaada31281e79d289e8167d464946fe53"
# tests/fakes/docker prints these for buildx imagetools inspect.
APP_DIGEST = "sha256:" + "a" * 64
PIPELINE_DIGEST = "sha256:" + "b" * 64
INSPECT = "docker buildx imagetools inspect --format {{.Manifest.Digest}}"


def deploy(repo, env, *args):
    return run([repo / "scripts" / "deploy.sh", *args], env)


@pytest.mark.parametrize("args", [
    ("stg", "v1.2.3"), ("prod", "main"), ("prod", "v1.2"), ("prod", "1.2.3"),
    ("dev", "main"), ("stg",), (),
])
def test_rejects_bad_arguments(vm_repo, args):
    repo, env, log = vm_repo
    result = deploy(repo, env, *args)
    assert result.returncode == 2
    assert "usage" in result.stderr
    assert calls(log) == []


def test_stg_deploys_main_by_its_commit_tag(vm_repo):
    repo, env, log = vm_repo
    result = deploy(repo, env, "stg", "main")
    assert result.returncode == 0, result.stderr
    lines = calls(log)
    assert "git rev-parse --verify --quiet origin/main^{commit}" in lines
    assert f"{INSPECT} ghcr.io/im-kenough/dsv-app:{TAG}" in lines
    assert f"{INSPECT} ghcr.io/im-kenough/dsv-pipeline:{TAG}" in lines
    assert f"git checkout --quiet --detach {SHA}" in lines
    assert "docker compose --profile pipeline pull --quiet" in lines
    assert "docker compose up -d --no-build --remove-orphans --wait --wait-timeout 600" in lines
    # One start of the whole stack; the nginx recreate is separate.
    assert len([line for line in lines if line.startswith("docker compose up") and not line.endswith("dsv-nginx")]) == 1
    assert ran(lines, "docker image prune")
    text = (repo / ".env").read_text()
    assert f"DSV_VERSION={TAG}\n" in text
    assert f"DSV_APP_DIGEST={APP_DIGEST}\n" in text
    assert f"DSV_PIPELINE_DIGEST={PIPELINE_DIGEST}\n" in text
    assert "kv-dsv-stg01-cac-001" in log.read_text()
    assert f"stg is running {TAG}" in result.stdout


def test_images_are_checked_before_checkout_secrets_and_start(vm_repo):
    repo, env, log = vm_repo
    assert deploy(repo, env, "stg", "main").returncode == 0
    lines = calls(log)
    assert (
        first(lines, INSPECT)
        < first(lines, "git checkout")
        < first(lines, "curl")
        < first(lines, "docker compose up")
    )


def test_missing_settings_file_stops_before_checkout(vm_repo):
    repo, env, log = vm_repo
    (repo / "deploy" / "stg.env").unlink()
    result = deploy(repo, env, "stg", "main")
    assert result.returncode == 1
    assert "deploy/stg.env-example" in result.stderr
    assert not ran(calls(log), "git")


def test_prod_deploys_a_release_tag(vm_repo):
    repo, env, log = vm_repo
    result = deploy(repo, env, "prod", "v1.2.3")
    assert result.returncode == 0, result.stderr
    lines = calls(log)
    assert "git rev-parse --verify --quiet refs/tags/v1.2.3^{commit}" in lines
    assert f"{INSPECT} ghcr.io/im-kenough/dsv-app:1.2.3" in lines
    text = (repo / ".env").read_text()
    assert "DSV_VERSION=1.2.3\n" in text
    assert f"DSV_APP_DIGEST={APP_DIGEST}\n" in text
    assert f"DSV_PIPELINE_DIGEST={PIPELINE_DIGEST}\n" in text
    assert "kv-dsv-prod01-cac-001" in log.read_text()


def test_unknown_tag_stops_before_anything(vm_repo):
    repo, env, log = vm_repo
    result = deploy(repo, env | {"FAKE_GIT_MISSING_REF": "1"}, "prod", "v9.9.9")
    assert result.returncode == 1
    assert "v9.9.9" in result.stderr
    lines = calls(log)
    assert not ran(lines, "docker")
    assert not ran(lines, "git checkout")


def test_missing_image_stops_before_changing_anything(vm_repo):
    repo, env, log = vm_repo
    result = deploy(repo, env | {"FAKE_MISSING_IMAGES": f"dsv-pipeline:{TAG}"}, "stg", "main")
    assert result.returncode == 1
    assert f"dsv-pipeline:{TAG}" in result.stderr
    assert "ci.yml" in result.stderr
    lines = calls(log)
    assert not ran(lines, "git checkout")
    assert not ran(lines, "curl")
    assert not ran(lines, "docker compose")
    assert not (repo / ".env").exists()


@pytest.mark.parametrize("bad_digest", ["", "not-a-digest", "sha256:ABC"])
def test_bad_digest_stops_before_changing_anything(vm_repo, bad_digest):
    repo, env, log = vm_repo
    result = deploy(repo, env | {"FAKE_NO_DIGEST": "dsv-app", "FAKE_DIGEST_OUTPUT": bad_digest}, "stg", "main")
    assert result.returncode == 1
    assert "digest" in result.stderr
    lines = calls(log)
    assert not ran(lines, "git checkout")
    assert not ran(lines, "curl")
    assert not ran(lines, "docker compose")
    assert not (repo / ".env").exists()


# The deploy workflows verify the images' signatures, then pass their digests here.
@pytest.mark.parametrize("name", ["DSV_VERIFIED_APP_DIGEST", "DSV_VERIFIED_PIPELINE_DIGEST"])
def test_an_image_other_than_the_verified_one_stops_before_changing_anything(vm_repo, name):
    repo, env, log = vm_repo
    result = deploy(repo, env | {name: "sha256:" + "c" * 64}, "stg", "main")
    assert result.returncode == 1
    assert "verified" in result.stderr
    lines = calls(log)
    assert not ran(lines, "git checkout")
    assert not ran(lines, "curl")
    assert not ran(lines, "docker compose")
    assert not (repo / ".env").exists()


@pytest.mark.parametrize("app, pipeline", [(APP_DIGEST, PIPELINE_DIGEST), ("", "")])
def test_verified_or_empty_digests_deploy(vm_repo, app, pipeline):
    repo, env, _ = vm_repo
    env |= {"DSV_VERIFIED_APP_DIGEST": app, "DSV_VERIFIED_PIPELINE_DIGEST": pipeline}
    result = deploy(repo, env, "stg", "main")
    assert result.returncode == 0, result.stderr


def test_vm_compose_runs_images_by_digest():
    text = (ROOT / "docker-compose.vm.yml").read_text()
    assert "image: ghcr.io/im-kenough/dsv-app:${DSV_VERSION:?}@${DSV_APP_DIGEST:?}\n" in text
    assert "image: ghcr.io/im-kenough/dsv-pipeline:${DSV_VERSION:?}@${DSV_PIPELINE_DIGEST:?}\n" in text


# Review focus 3: a dirty or diverged checkout on the VM.
def test_failed_checkout_stops_before_containers_change(vm_repo):
    repo, env, log = vm_repo
    result = deploy(repo, env | {"FAKE_GIT_CHECKOUT_FAIL": "1"}, "stg", "main")
    assert result.returncode == 1
    assert "checkout" in result.stderr
    lines = calls(log)
    assert not ran(lines, "curl")
    assert not ran(lines, "docker compose")


# Review focus 5: the data load fails after --wait returns.
def test_unhealthy_service_fails_the_deploy_with_its_logs(vm_repo):
    repo, env, log = vm_repo
    result = deploy(repo, env | {
        "FAKE_UP_EXIT": "1",
        "FAKE_PS_JSON": '{"Service":"dsv-app","State":"running","ExitCode":0,"Health":"unhealthy"}',
    }, "stg", "main")
    assert result.returncode == 1
    assert "fake logs for dsv-app" in result.stderr
    assert not ran(calls(log), "docker image prune")


def test_start_failure_skips_the_data_load(vm_repo):
    repo, env, log = vm_repo
    result = deploy(repo, env | {"FAKE_UP_EXIT": "1"}, "stg", "main")
    assert result.returncode == 1
    assert "FAILED" in result.stderr
    assert not ran(calls(log), "docker compose --profile pipeline run")


# Review focus 4: repeated deploys keep .env self-contained.
def test_repeated_deploys_keep_one_version_line(vm_repo):
    repo, env, _ = vm_repo
    assert deploy(repo, env, "stg", "main").returncode == 0
    second = env | {"FAKE_GIT_SHA": SECOND_SHA}
    assert deploy(repo, second, "stg", "main").returncode == 0
    text = (repo / ".env").read_text()
    assert text.count("DSV_VERSION=") == 1
    assert f"DSV_VERSION=sha-{SECOND_SHA[:7]}\n" in text
    assert text.count("DSV_APP_DIGEST=") == 1
    assert text.count("DSV_PIPELINE_DIGEST=") == 1
    assert text.count("COMPOSE_FILE=") == 1


# Tunnel readiness comes from its Compose health check, which up --wait waits on.
def test_deploy_has_no_tunnel_retry_loop(vm_repo):
    repo, env, log = vm_repo
    assert deploy(repo, env, "stg", "main").returncode == 0
    lines = calls(log)
    assert not [line for line in lines if line.startswith("docker compose exec") and "dsv-tunnel" in line]
    assert not ran(lines, "docker compose logs")


def test_unhealthy_tunnel_fails_the_deploy_with_its_logs(vm_repo):
    repo, env, log = vm_repo
    result = deploy(repo, env | {
        "FAKE_UP_EXIT": "1",
        "FAKE_PS_JSON": '{"Service":"dsv-tunnel","State":"running","ExitCode":0,"Health":"unhealthy"}',
    }, "stg", "main")
    assert result.returncode == 1
    assert "fake logs for dsv-tunnel" in result.stderr
    assert not ran(calls(log), "docker image prune")


# Review focus 3: local edits that don't conflict with the target commit
# would survive the checkout and run under the new version's name.
def test_dirty_tree_stops_before_anything_changes(vm_repo):
    repo, env, log = vm_repo
    result = deploy(repo, env | {"FAKE_GIT_DIRTY": " M docker-compose.vm.yml"}, "stg", "main")
    assert result.returncode == 1
    assert "docker-compose.vm.yml" in result.stderr
    lines = calls(log)
    assert not ran(lines, "git checkout")
    assert not ran(lines, "docker")
    assert not ran(lines, "curl")


def test_smoke_check_confirms_containers_cannot_reach_imds(vm_repo):
    repo, env, log = vm_repo
    assert deploy(repo, env, "stg", "main").returncode == 0
    # IMDS answers 400 without these, which a bare wget would read as blocked.
    imds = [line for line in calls(log)
            if "169.254.169.254" in line and line.startswith("docker compose exec")]
    assert len(imds) == 1
    assert "Metadata: true" in imds[0]
    assert "api-version=" in imds[0]


def test_reachable_imds_fails_the_deploy(vm_repo):
    repo, env, log = vm_repo
    result = deploy(repo, {**env, "FAKE_IMDS_REACHABLE": "1"}, "stg", "main")
    assert result.returncode != 0
    assert "IMDS" in result.stderr


def test_dev_builds_and_starts_the_working_tree(vm_repo):
    repo, env, log = vm_repo
    result = deploy(repo, env, "dev")
    assert result.returncode == 0, result.stderr
    lines = calls(log)
    assert not ran(lines, "git")  # deploys the working tree as it is
    assert not ran(lines, "curl")  # no IMDS or Key Vault
    assert not any("imagetools" in line or "manifest" in line for line in lines)
    assert not ran(lines, "docker compose pull")
    assert (
        first(lines, "docker compose up -d --build --remove-orphans --wait")
        < first(lines, MIGRATE)
        < first(lines, "az account get-access-token")
        < first(lines, "docker compose --profile pipeline run")
    )
    # /readyz, not /healthz: it fails when the app can't reach the database,
    # for example after a password change Postgres never got.
    assert ("docker compose exec -T dsv-nginx wget -q -O /dev/null "
            "http://127.0.0.1/readyz") in lines
    assert "DSV_DB_PASSWORD='dev-db-password'\n" in (repo / ".env").read_text()
    assert "http://localhost:8080" in result.stdout


LOAD = "docker compose --profile pipeline run"
DEV_PRUNE = "docker image prune -f --filter dangling=true --filter label=com.docker.compose.project=dsv"


def test_dev_prunes_only_dangling_dsv_images_after_the_load(vm_repo):
    """Each dev rebuild leaves the old dsv layers behind as dangling images."""
    repo, env, log = vm_repo
    assert deploy(repo, env, "dev").returncode == 0
    lines = calls(log)
    prunes = [line for line in lines if line.startswith("docker image prune")]
    assert prunes == [DEV_PRUNE]
    # -a would delete other projects' base images on a workstation
    assert not any(flag in prunes[0].split() for flag in ("-a", "-af", "--all"))
    assert first(lines, LOAD) < first(lines, DEV_PRUNE)


def test_dev_does_not_prune_when_the_stack_fails_to_start(vm_repo):
    repo, env, log = vm_repo
    assert deploy(repo, env | {"FAKE_UP_EXIT": "1"}, "dev").returncode != 0
    assert not ran(calls(log), "docker image prune")


def test_failed_dev_prune_only_warns(vm_repo):
    repo, env, log = vm_repo
    result = deploy(repo, env | {"FAKE_PRUNE_EXIT": "1"}, "dev")
    assert result.returncode == 0, result.stderr
    assert "http://localhost:8080" in result.stdout
    assert "deploy: warning:" in result.stderr
    assert "images" in result.stderr


def test_data_loads_after_the_stack_is_healthy_and_migrated(vm_repo):
    repo, env, log = vm_repo
    assert deploy(repo, env, "stg", "main").returncode == 0
    lines = calls(log)
    assert (
        first(lines, "docker compose --profile pipeline pull")
        < first(lines, "docker compose up -d --no-build --remove-orphans --wait")
        < first(lines, MIGRATE)
        < first(lines, LOAD)
        < first(lines, "docker image prune")
    )
    # load, never run or ingest: deploys never contact Toronto Open Data.
    assert lines[first(lines, LOAD)].endswith("dsv-pipeline load")


def test_failed_migration_fails_the_deploy_before_loading(vm_repo):
    repo, env, log = vm_repo
    result = deploy(repo, env | {"FAKE_MIGRATE_EXIT": "1"}, "stg", "main")
    assert result.returncode == 1
    assert "fake logs for dsv-db" in result.stderr
    assert not ran(calls(log), LOAD)


def test_failed_load_with_data_warns_and_keeps_serving(vm_repo):
    repo, env, log = vm_repo
    result = deploy(repo, env | {"FAKE_PIPELINE_EXIT": "1", "FAKE_DB_HAS_ROWS": "t"}, "stg", "main")
    assert result.returncode == 0, result.stderr
    assert "serving the data already in the database" in result.stderr


def test_failed_load_into_an_empty_database_fails_the_deploy(vm_repo):
    repo, env, log = vm_repo
    result = deploy(repo, env | {"FAKE_PIPELINE_EXIT": "1", "FAKE_DB_HAS_ROWS": "f"}, "stg", "main")
    assert result.returncode == 3
    assert "empty database" in result.stderr
    assert not ran(calls(log), "docker image prune")


def test_failed_load_with_the_database_down_fails_without_exit_3(vm_repo):
    # A database outage is not an empty database: don't ask Ansible to reseed.
    repo, env, log = vm_repo
    result = deploy(repo, env | {"FAKE_PIPELINE_EXIT": "1", "FAKE_DB_DOWN": "1"}, "stg", "main")
    assert result.returncode == 1
    assert "fake logs for dsv-db" in result.stderr


def test_nginx_is_recreated_so_it_reads_the_new_config(vm_repo):
    """nginx.conf is a single-file bind mount: git checkout swaps the file, but
    a running nginx keeps the old one until its container is recreated."""
    repo, env, log = vm_repo
    assert deploy(repo, env, "stg", "main").returncode == 0
    lines = calls(log)
    recreate = first(lines, "docker compose up -d --wait --force-recreate --no-deps dsv-nginx")
    assert first(lines, "docker compose up -d --no-build --remove-orphans --wait") < recreate
    assert recreate < first(lines, "docker compose exec -T dsv-nginx wget -q -O /dev/null http://127.0.0.1/readyz")


def test_postgres_rereads_pg_hba_on_every_deploy(vm_repo):
    """Compose doesn't recreate dsv-db when only pg_hba.conf changed."""
    repo, env, log = vm_repo
    assert deploy(repo, env, "stg", "main").returncode == 0
    lines = calls(log)
    assert first(lines, "docker compose up -d") < first(lines, "psql stdin: SELECT pg_reload_conf()")


def test_search_cache_is_warmed_after_the_load(vm_repo):
    """A fresh load leaves search cold on a small VM: the first searches
    timed out with HTTP 500 on stg02."""
    repo, env, log = vm_repo
    assert deploy(repo, env, "stg", "main").returncode == 0
    lines = calls(log)
    assert first(lines, LOAD) < next(i for i, line in enumerate(lines) if "pg_prewarm(" in line)


def test_failed_warm_up_only_warns(vm_repo):
    repo, env, log = vm_repo
    result = deploy(repo, env | {"FAKE_PREWARM_EXIT": "1"}, "stg", "main")
    assert result.returncode == 0, result.stderr
    assert "warm" in result.stderr


# Grafana reads its admin password setting only when it creates its database.
def test_grafana_admin_password_is_set_on_every_vm_deploy(vm_repo):
    repo, env, log = vm_repo
    assert deploy(repo, env, "stg", "main").returncode == 0
    lines = calls(log)
    [reset] = [line for line in lines if "reset-admin-password" in line]
    assert reset.startswith("docker compose exec -T dsv-analytics ")
    assert "--password-from-stdin" in reset
    assert " sh " not in reset  # the image has no shell
    assert "grafana-secret-4" not in log.read_text()
    assert first(lines, "docker compose up") < lines.index(reset)


# Each version's scripts only work with that version's files: a rollback failed
# because the old fetch-secrets.sh didn't write what the new deploy.sh read.
def scripts_of_another_version(tmp_path):
    scripts = tmp_path / "other-version"
    scripts.mkdir()
    (scripts / "deploy.sh").write_text('#!/usr/bin/env bash\necho "other deploy.sh: $*"\nexit 3\n')
    return {"FAKE_GIT_HEAD": SECOND_SHA, "FAKE_GIT_SCRIPTS": str(scripts)}


def test_a_version_with_other_scripts_deploys_with_its_own(vm_repo, tmp_path):
    repo, env, log = vm_repo
    result = deploy(repo, env | scripts_of_another_version(tmp_path), "prod", "v1.2.3")
    assert result.returncode == 3  # its exit code, which Ansible reads
    assert "other deploy.sh: prod v1.2.3" in result.stdout
    lines = calls(log)
    assert not ran(lines, "curl")
    assert not ran(lines, "docker compose")


def test_the_handover_keeps_the_verified_digests(vm_repo, tmp_path):
    repo, env, _ = vm_repo
    env |= scripts_of_another_version(tmp_path)
    env |= {"DSV_VERIFIED_APP_DIGEST": APP_DIGEST, "DSV_VERIFIED_PIPELINE_DIGEST": PIPELINE_DIGEST}
    (tmp_path / "other-version" / "deploy.sh").write_text(
        '#!/usr/bin/env bash\necho "got $DSV_VERIFIED_APP_DIGEST $DSV_VERIFIED_PIPELINE_DIGEST"\n')
    result = deploy(repo, env, "prod", "v1.2.3")
    assert f"got {APP_DIGEST} {PIPELINE_DIGEST}" in result.stdout


def test_the_handover_happens_once(vm_repo, tmp_path):
    repo, env, log = vm_repo
    env |= scripts_of_another_version(tmp_path)
    # The other version's deploy.sh is this one, so it would hand over again.
    shutil.copy(repo / "scripts" / "deploy.sh", env["FAKE_GIT_SCRIPTS"])
    result = deploy(repo, env, "prod", "v1.2.3")
    assert result.returncode == 0, result.stderr
    assert len([line for line in calls(log) if line.startswith("git checkout")]) == 2
    assert "prod is running 1.2.3" in result.stdout


def test_a_version_with_the_same_scripts_just_carries_on(vm_repo):
    repo, env, log = vm_repo
    assert deploy(repo, env | {"FAKE_GIT_HEAD": SECOND_SHA}, "prod", "v1.2.3").returncode == 0
    assert len([line for line in calls(log) if line.startswith("git checkout")]) == 1


# v0.8.0's deploy.sh would print container logs into the public job log.
def test_logs_off_refuses_a_version_that_ignores_it(vm_repo):
    repo, env, log = vm_repo
    env |= {"FAKE_GIT_NO_LOGS_SETTING": "1"}
    result = deploy(repo, env | {"DSV_DEPLOY_LOGS": "off"}, "prod", "v0.8.0")
    assert result.returncode == 1
    assert "v0.8.0 is too old for this workflow" in result.stderr
    assert not ran(calls(log), "git checkout")
    assert deploy(repo, env, "prod", "v0.8.0").returncode == 0  # make deploy-dsv-app


# Docker Hardened Images refuse anonymous pulls.
def test_vm_deploy_logs_in_to_dhi_only_for_the_pull(vm_repo):
    repo, env, log = vm_repo
    assert deploy(repo, env, "stg", "main").returncode == 0
    lines = calls(log)
    assert (
        first(lines, "docker login dhi.io --username dhi-user-6 --password-stdin")
        < first(lines, "docker compose --profile pipeline pull")
        < first(lines, "docker logout dhi.io")
        < first(lines, "docker compose up")
    )
    assert "dhi-secret-7" not in log.read_text()
    # The login stays in Key Vault: .env is on the disk, and in its snapshots.
    assert "dhi" not in (repo / ".env").read_text().lower()


def test_missing_dhi_login_names_the_secret_and_changes_no_containers(vm_repo):
    repo, env, log = vm_repo
    os.remove(os.path.join(env["FAKE_SECRETS_DIR"], "dsv-dhi-token"))
    result = deploy(repo, env, "stg", "main")
    assert result.returncode == 1
    assert "can't read dsv-dhi-token from kv-dsv-stg01-cac-001: SecretNotFound" in result.stderr
    assert not ran(calls(log), "docker login")
    assert not ran(calls(log), "docker compose up")


@pytest.mark.parametrize("fake", ["FAKE_LOGIN_EXIT", "FAKE_PULL_EXIT"])
def test_failed_login_or_pull_changes_no_containers(vm_repo, fake):
    repo, env, log = vm_repo
    assert deploy(repo, env | {fake: "1"}, "stg", "main").returncode == 1
    lines = calls(log)
    assert not ran(lines, "docker compose up")
    assert ran(lines, "docker logout dhi.io")


# Ctrl-C, a stopped Run Command, and a dropped SSH session.
@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_a_deploy_stopped_mid_pull_still_logs_out(vm_repo, tmp_path, sig):
    repo, env, log = vm_repo
    started = tmp_path / "pull-started"
    proc = subprocess.Popen([str(repo / "scripts" / "deploy.sh"), "stg", "main"],
                            env=env | {"FAKE_PULL_HANG": str(started)},
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    try:
        # Wait for the fake docker to say it is pulling, then interrupt it.
        deadline = time.monotonic() + 30
        while not started.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert started.exists(), "the fake docker never reached the pull"
        os.killpg(proc.pid, sig)
        proc.communicate(timeout=30)
    finally:
        # Never leave the script or the fake docker running if the test fails.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.communicate()  # reap it and close its pipes
    assert proc.returncode != 0
    lines = calls(log)
    assert ran(lines, "docker logout dhi.io")
    assert not ran(lines, "docker compose up")


def test_failed_grafana_password_reset_fails_the_deploy(vm_repo):
    repo, env, _ = vm_repo
    result = deploy(repo, env | {"FAKE_GRAFANA_RESET_EXIT": "1"}, "stg", "main")
    assert result.returncode == 1
    assert "fake logs for dsv-analytics" in result.stderr


# The CD job's log is public, and container logs hold visitors' addresses and searches.
def test_deploy_logs_off_keeps_container_logs_on_the_vm(vm_repo):
    repo, env, log = vm_repo
    result = deploy(repo, env | {"FAKE_UP_EXIT": "1", "DSV_DEPLOY_LOGS": "off",
        "FAKE_PS_JSON": '{"Service":"dsv-app","State":"running","ExitCode":0,"Health":"unhealthy"}',
    }, "stg", "main")
    assert result.returncode == 1
    assert "fake logs" not in result.stderr
    assert not ran(calls(log), "docker compose logs")
    assert "docker compose logs --tail 50 dsv-app" in result.stderr


# Review focus 5: compose run --rm leaves no container using the pipeline
# image, so prune -a deletes it.
def test_pipeline_image_is_pulled_again_after_prune(vm_repo):
    repo, env, log = vm_repo
    assert deploy(repo, env, "stg", "main").returncode == 0
    lines = calls(log)
    prune = first(lines, "docker image prune")
    assert "docker compose --profile pipeline pull --quiet dsv-pipeline" in lines[prune + 1:]


def test_dev_without_az_login_and_an_empty_database_fails(vm_repo):
    repo, env, log = vm_repo
    result = deploy(repo, env | {"FAKE_AZ_LOGGED_OUT": "1", "FAKE_DB_HAS_ROWS": "f"}, "dev")
    assert result.returncode == 3
    assert "az login" in result.stderr


def test_dev_without_az_login_keeps_existing_data(vm_repo):
    repo, env, log = vm_repo
    result = deploy(repo, env | {"FAKE_AZ_LOGGED_OUT": "1"}, "dev")
    assert result.returncode == 0, result.stderr
    assert "serving the data already in the database" in result.stderr


@pytest.mark.parametrize("args", [
    ("stg02", "v1.2.3"), ("prod01", "main"), ("dev01",), ("stg2", "main"), ("qa01", "main"),
])
def test_numbered_envs_follow_their_type_rules(vm_repo, args):
    repo, env, log = vm_repo
    write_settings(repo, "stg02", "kv-dsv-stg02-cac-001", "stdsvstg02cac001", "stg02.dinesafeviz.com")
    write_settings(repo, "prod01", "kv-dsv-prod01-cac-001", "stdsvprod01cac001", "dinesafeviz.com")
    result = deploy(repo, env, *args)
    assert result.returncode == 2
    assert "usage" in result.stderr
    assert calls(log) == []


def test_stg02_deploys_main_from_its_own_settings(vm_repo):
    repo, env, log = vm_repo
    write_settings(repo, "stg02", "kv-dsv-stg02-cac-001", "stdsvstg02cac001", "stg02.dinesafeviz.com")
    result = deploy(repo, env, "stg02", "main")
    assert result.returncode == 0, result.stderr
    lines = calls(log)
    assert "git rev-parse --verify --quiet origin/main^{commit}" in lines
    assert "kv-dsv-stg02-cac-001" in log.read_text()
    assert "kv-dsv-stg01" not in log.read_text()
    assert f"stg02 is running {TAG}" in result.stdout


def test_prod01_deploys_a_release_tag(vm_repo):
    repo, env, log = vm_repo
    write_settings(repo, "prod01", "kv-dsv-prod01-cac-001", "stdsvprod01cac001", "dinesafeviz.com")
    result = deploy(repo, env, "prod01", "v1.2.3")
    assert result.returncode == 0, result.stderr
    assert "git rev-parse --verify --quiet refs/tags/v1.2.3^{commit}" in calls(log)


# Postgres keeps the old passwords after a rotation in Key Vault, and the app
# already uses the new one, so they're set before the /readyz smoke test.
@pytest.mark.parametrize("args", [("stg", "main"), ("dev",)])
def test_database_passwords_are_set_on_every_deploy(vm_repo, args):
    repo, env, log = vm_repo
    assert deploy(repo, env, *args).returncode == 0
    lines = calls(log)
    assert (
        first(lines, "docker compose up -d")
        < first(lines, MIGRATE)
        < first(lines, "docker compose exec -T dsv-db bash -s")
        < first(lines, "docker compose exec -T dsv-nginx wget -q -O /dev/null http://127.0.0.1/readyz")
    )
    assert "app-secret-3" not in log.read_text()


def test_failed_database_password_change_fails_the_deploy(vm_repo):
    repo, env, _ = vm_repo
    result = deploy(repo, env | {"FAKE_DB_PASSWORDS_EXIT": "1"}, "stg", "main")
    assert result.returncode == 1
    assert "fake logs for dsv-db" in result.stderr
