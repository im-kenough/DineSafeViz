"""Tests for the shared helpers in tests/helpers.py."""
from helpers import has_line


def test_has_line_matches_any_line_with_multiline():
    assert has_line("a\nb: 1", r"^b:")
    assert not has_line("a\nb: 1", r"^c:")
