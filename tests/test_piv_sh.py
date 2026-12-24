"""scripts/piv.sh with fake curl and make (tests/fakes) and a stand-in for the
browser-test venv's python, so nothing reaches a real site."""
import re
from datetime import datetime, timedelta, timezone

import pytest

from helpers import ROOT, calls, ran, run, write_fake_venv_python

BROWSER_FILES = sorted(p.stem for p in (ROOT / "tests" / "e2e").glob("test_*.py"))
HOSTS = {
    "stg01": "stg01.dinesafeviz.com",
    "stg02": "stg02.dinesafeviz.com",
    "prod01": "dinesafeviz.com",
}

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
    """Runs piv.sh with the browser-test venv installed. Returns (run_piv, env, log, venv)."""
    env, log = fake_env
    venv = tmp_path / ".cache" / "dsv-e2e" / "venv"
    write_fake_venv_python(venv)
    (venv / ".installed").touch()

    def run_piv(*args, **settings):
        return run([ROOT / "scripts" / "piv.sh", *args], env | settings)

    return run_piv, env, log, venv


def rows(result):
    """(group, result, text) for each row printed."""
    found = re.findall(r"^(\S+) +(PASS|FAIL|SKIP) +(.*)$", result.stdout, re.M)
    return [row for row in found if row[0] != "result:"]


def row(result, text):
    """The one row whose text starts with text."""
    [match] = [r for r in rows(result) if r[2].startswith(text)]
    return match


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
    broken = run_piv("prod01", FAKE_CERT_INVALID="1")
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
    assert names == {"certificate", "healthz", "readyz", "www-redirect", "analytics-login", *BROWSER_FILES}
    assert f"[artifacts={log_dir}/browser/{BROWSER_FILES[0]}]" in log.read_text()
