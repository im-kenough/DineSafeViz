"""Tests for the shared helpers in tests/helpers.py."""
import re

from helpers import ROOT, has_line


def test_has_line_matches_any_line_with_multiline():
    assert has_line("a\nb: 1", r"^b:")
    assert not has_line("a\nb: 1", r"^c:")


def test_has_line_defined_only_in_helpers():
    defs = [p.name for p in (ROOT / "tests").glob("*.py") if re.search(r"^def has_line\(", p.read_text(), re.M)]
    assert defs == ["helpers.py"]
