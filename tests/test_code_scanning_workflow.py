"""Structural checks of the Trivy IaC job in code-scanning.yml.

Reads the file as plain text (no YAML library in CI), matching lines by regex.
"""
import re

from helpers import ROOT, has_line

CODE_SCANNING = (ROOT / ".github/workflows/code-scanning.yml").read_text()


def job(name):
    """A job's body, from its header to the next top-level job (or EOF)."""
    match = re.search(rf"^  {name}:\n((?:(?:    .*)?\n)+)", CODE_SCANNING, re.MULTILINE)
    return match.group(1) if match else ""


TRIVY_CONFIG = job("trivy-config")


# --- trivy-config: push and weekly SARIF only (PRs get the table in ci.yml) -----

def test_trivy_config_job_skips_pull_requests():
    assert TRIVY_CONFIG
    assert has_line(TRIVY_CONFIG, r"^    if: github\.event_name != 'pull_request'$")


def test_trivy_config_job_scans_once_to_sarif_and_uploads():
    assert TRIVY_CONFIG.count("uses: aquasecurity/trivy-action@") == 1
    assert "format: table" not in TRIVY_CONFIG
    assert has_line(TRIVY_CONFIG, r"^          format: sarif$")
    assert has_line(TRIVY_CONFIG, r"^          output: trivy-config\.sarif$")
    assert has_line(TRIVY_CONFIG, r"^          category: trivy-config$")
