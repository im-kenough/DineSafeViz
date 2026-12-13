"""The root pytest.ini sets the import path once, instead of import path edits in each test."""
import configparser
import subprocess

from helpers import ROOT


def test_pytest_ini_sets_pythonpath():
    config = configparser.ConfigParser()
    config.read(ROOT / "pytest.ini")
    assert config["pytest"]["pythonpath"].split() == [
        "src/dsv-app",
        "src/dsv-pipeline",
        "src/dsv-pipeline/tests",
    ]


def test_no_test_edits_the_import_path():
    result = subprocess.run(
        ["grep", "-rn", r"sys\.path", "tests", "src", "--include=*.py"],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert result.stdout == ""
