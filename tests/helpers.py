"""Paths and helpers shared by the repo-level tests.

These tests cover the Azure VM deployment files: the deploy scripts, the
Compose override, the nginx config, and the database init scripts. App and
data-loader unit tests stay in src/dsv-app/tests and src/dsv-pipeline/tests.
"""
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FAKES = Path(__file__).resolve().parent / "fakes"


def compose_image(repo):
    """The image docker-compose.yml runs for repo (e.g. "nginx"), digest
    included, so tests follow Dependabot's bumps."""
    return re.search(rf"image: (dhi\.io/{repo}:\S+)", (ROOT / "docker-compose.yml").read_text())[1]

# Values the fake Key Vault returns, keyed by secret name. Kept obviously fake
# on purpose: real-looking values trip the gitleaks secret scan.
SECRETS = {
    "dsv-db-password": "super-secret-1",
    "dsv-db-migrator-password": "migrator-secret-2",
    "dsv-db-app-password": "app-secret-3",
    "dsv-analytics-admin-password": "grafana-secret-4",
    "dsv-db-grafana-password": "ro-5",
    "dsv-tunnel-token": "eyJhIjoiZmFrZSJ9",
    "dsv-dhi-username": "dhi-user-6",
    "dsv-dhi-token": "dhi-secret-7",
}

# Workflow tests read the YAML as plain text (no YAML library in CI).
def run_scripts(text):
    """Every run: script in a workflow, as one string each.

    Handles block scripts (run: | or >), one-line and quoted values, values
    that wrap onto more lines, and one-line steps ({name: x, run: ...}).
    Skips defaults: run:, which holds settings, not a script."""
    scripts = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        flow = re.match(r"^\s*- \{.*\brun:\s*('[^']*'|\"[^\"]*\"|[^,}]*)", line)
        if flow:
            scripts.append(flow.group(1))
            continue
        match = re.match(r"^(\s*)(- )?run:\s*(.*)$", line)
        if not match or (i > 0 and lines[i - 1].strip() == "defaults:"):
            continue
        # Column of the run key itself (after "- " when it starts the step).
        key_indent = len(match.group(1)) + len(match.group(2) or "")
        rest = match.group(3)
        body = [] if rest.startswith(("|", ">")) else [rest]
        for later in lines[i + 1:]:
            if later.strip() and len(later) - len(later.lstrip()) <= key_indent:
                break
            body.append(later)
        scripts.append("\n".join(body))
    return scripts


def run_step(text, name, env, cwd=ROOT):
    """Run the script of the workflow step called name, the way GitHub's runner
    does (bash -e), with the fakes from env on PATH.

    Returns (result, outputs, summary): what the step wrote to $GITHUB_OUTPUT
    and to $GITHUB_STEP_SUMMARY."""
    step = text.split(f"- name: {name}\n", 1)[1].split("- name: ", 1)[0]
    [script] = run_scripts(step)
    with tempfile.TemporaryDirectory() as tmp:
        output, summary = Path(tmp, "output"), Path(tmp, "summary")
        output.touch()
        summary.touch()
        result = run(["bash", "-e", "-c", script],
                     env | {"GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(summary)}, cwd=cwd)
        return result, output.read_text(), summary.read_text()


def has_line(text, pattern):
    """True when pattern matches in text, with ^ and $ matching at each line."""
    return re.search(pattern, text, re.MULTILINE) is not None


# The Terraform stacks in infra/terraform/dsv.
STACKS = ["10-infra", "15-cloudflare", "20-vms"]


def make_infra_repo(tmp_path, env_names=("stg02",)):
    """A temp repo with a copy of infra/scripts (plus scripts/lib.sh, which
    its lib.sh sources), empty STACKS and, for each env, a backend.hcl and an
    empty .tfvars per stack. Returns the repo dir."""
    repo = tmp_path / "repo"
    shutil.copytree(ROOT / "infra" / "scripts", repo / "infra" / "scripts")
    (repo / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "lib.sh", repo / "scripts" / "lib.sh")
    dsv = repo / "infra" / "terraform" / "dsv"
    for stack in STACKS:
        (dsv / stack).mkdir(parents=True)
    for env_name in env_names:
        envs = dsv / "envs" / env_name
        envs.mkdir(parents=True)
        (envs / "backend.hcl").write_text('resource_group_name = "rg-dsv-tf-x"\n')
        for stack in STACKS:
            (envs / f"{stack}.tfvars").write_text("")
    return repo


def run(cmd, env, cwd=None, input=None):
    """Run a command with an explicit environment and capture its output.
    input, if given, is sent to the command's stdin."""
    return subprocess.run(
        [str(c) for c in cmd],
        env=env,
        cwd=cwd,
        input=input,
        capture_output=True,
        text=True,
        timeout=120,
    )


def stop_midway(cmd, env, started, sig):
    """Run a script, wait until the file `started` exists (a fake command
    creates it, then blocks), and send sig to the script and its commands.
    Returns the script's exit code."""
    proc = subprocess.Popen([str(c) for c in cmd], env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, start_new_session=True)
    try:
        deadline = time.monotonic() + 30
        while not started.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert started.exists(), "the fake command never ran"
        os.killpg(proc.pid, sig)
        proc.communicate(timeout=30)
    finally:
        # Never leave the script or the fake command running if the test fails.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.communicate()  # reap it and close its pipes
    return proc.returncode


def host_env():
    """The minimal environment the real docker CLI needs."""
    return {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"]}


def ignored(path):
    """True if a .gitignore rule matches path (relative to ROOT), tracked or not."""
    result = subprocess.run(["git", "check-ignore", "--no-index", "-q", path], cwd=ROOT)
    # 0 is ignored and 1 is not. Anything else (128) is a git error, not an answer.
    assert result.returncode in (0, 1), f"git check-ignore failed on {path}"
    return result.returncode == 0


def docker(*args, check=True):
    return subprocess.run(
        ["docker", *args], capture_output=True, text=True, check=check, timeout=120
    )


# The fakes in tests/fakes append each command line to a log; these read it.
def db_psql_command():
    """db_psql's psql command line, read from scripts/lib.sh so its flags can
    change freely. Only the quoted 'psql ...' inside db_psql() counts."""
    lib_sh = ROOT / "scripts" / "lib.sh"
    match = re.search(r"^db_psql\(\) \{.*?'(psql [^']*)'", lib_sh.read_text(), re.M | re.S)
    if not match:
        raise RuntimeError(f"no 'psql ...' command line found in db_psql() in {lib_sh}")
    return match[1]


DB_PSQL = db_psql_command()
# How the docker fake logs one migration from apply_migrations.
MIGRATE = f"docker compose exec -T dsv-db sh -c {DB_PSQL} psql -1 -c SELECT pg_advisory_xact_lock"


def calls(log):
    return log.read_text().splitlines()


def first(lines, prefix):
    return next(i for i, line in enumerate(lines) if line.startswith(prefix))


def ran(lines, prefix):
    return any(line.startswith(prefix) for line in lines)


def at(lines, text):
    """Index of the first line containing text (for make -n output)."""
    return next(i for i, line in enumerate(lines) if text in line)


def write_fake_venv_python(venv_dir):
    """Stands in for the browser-test venv's python: logs the call, the URL
    and the artifacts dir it was given, and exits $FAKE_PYTEST_EXIT (default 0)."""
    python = venv_dir / "bin" / "python"
    python.parent.mkdir(parents=True, exist_ok=True)
    python.write_text(
        '#!/usr/bin/env bash\n'
        'echo "python $* [url=$DSV_E2E_URL] [artifacts=${DSV_E2E_ARTIFACTS:-}]" >> "$FAKE_LOG"\n'
        'exit "${FAKE_PYTEST_EXIT:-0}"\n'
    )
    python.chmod(0o755)


def write_settings(repo, env_name, vault, account, host):
    """deploy/<env_name>.env as Ansible's dsv_app role writes it (Task 16)."""
    (repo / "deploy" / f"{env_name}.env").write_text(
        f"DSV_KEY_VAULT={vault}\n"
        f"DSV_STORAGE_ACCOUNT={account}\n"
        "DSV_DB_NAME=dinesafe\n"
        "DSV_DB_USER=dsv_admin\n"
        "DSV_ANALYTICS_ADMIN_USER=dsv-analytics-admin\n"
        f"DSV_ANALYTICS_ROOT_URL=https://{host}/analytics/\n"
    )


def check_doc_refs(page, user_made=()):
    """Fail if a doc names a repo path, make target or relative link that
    doesn't exist. Paths in user_made are gitignored files the operator makes
    from an example, so only their folder has to exist. Paths with a <...>
    placeholder are skipped."""
    text = page.read_text()
    paths = {
        word.split(":")[0]
        for span in re.findall(r"`([^`]+)`", text)
        for word in span.split()
        if re.match(r"(infra|docs|tests|src|scripts)/", word) and "<" not in word
    }
    assert paths
    for path in paths:
        if path in user_made:
            assert (ROOT / path).parent.is_dir(), path
        else:
            assert (ROOT / path).exists(), path

    make_text = (ROOT / "Makefile").read_text() + "".join(
        p.read_text() for p in (ROOT / "infra" / "make").glob("*.mk")
    )
    targets = set(re.findall(r"^([a-z][a-z0-9-]*):", make_text, re.M))
    # Only look in code (fenced blocks and `inline` spans), so prose like
    # "make sure" isn't read as a make target.
    fenced = re.findall(r"```(.*?)```", text, re.S)
    inline = re.findall(r"`([^`]+)`", re.sub(r"```.*?```", "", text, flags=re.S))
    code = "\n".join(fenced + inline)
    for target in re.findall(r"make ([a-z][a-z0-9-]*)", code):
        assert target in targets, target

    for link in re.findall(r"\]\(([^)#:]+)(?:#[^)]*)?\)", text):
        assert (page.parent / link).exists(), link


def check_no_ids(page):
    """Fail if a doc holds a GUID (subscription, tenant or app ID)."""
    text = page.read_text()
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", text, re.I)
