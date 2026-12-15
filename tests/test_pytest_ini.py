"""The root pytest.ini sets the import path once, instead of import path edits in each test."""
import subprocess

from helpers import ROOT


def test_no_test_edits_the_import_path():
    result = subprocess.run(
        ["grep", "-rn", r"sys\.path", "tests", "src", "--include=*.py"],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert result.stdout == ""
