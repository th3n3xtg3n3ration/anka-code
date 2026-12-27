# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""anka changes: the notes of one release from the changelog, and a clear word when there are none."""

import pytest
from typer.testing import CliRunner

from anka.cli import changes
from anka.cli.main import app

SAMPLE = """# Changelog

Intro text.

## 0.2.0 (2026-02-01)

New for you:

- Second thing.

## 0.1.0 (2026-01-01)

- First thing.
"""


@pytest.fixture
def notes_file(tmp_path):
    path = tmp_path / "CHANGELOG.md"
    path.write_text(SAMPLE, encoding="utf-8")
    return path


def test_parse_keeps_each_release_in_order():
    releases = changes.parse(SAMPLE)
    assert list(releases) == ["0.2.0", "0.1.0"]
    assert releases["0.1.0"] == ["- First thing."]


def test_the_newest_release_is_shown_without_a_version(notes_file):
    code, lines = changes.notes("", notes_file)
    assert code == 0
    assert lines[0] == "Anka Code 0.2.0"
    assert "- Second thing." in lines
    assert "- First thing." not in lines


@pytest.mark.parametrize("wanted", ["0.1.0", "v0.1.0", " 0.1.0 "])
def test_a_named_version_is_found_with_or_without_v(notes_file, wanted):
    code, lines = changes.notes(wanted, notes_file)
    assert code == 0
    assert "- First thing." in lines


def test_an_unknown_version_is_a_failure_that_lists_the_known_ones(notes_file):
    code, lines = changes.notes("9.9.9", notes_file)
    assert code == 1
    assert "0.2.0, 0.1.0" in lines[0]


def test_a_hostile_version_text_is_not_read_as_a_path(notes_file):
    code, lines = changes.notes("../../etc/passwd", notes_file)
    assert code == 1
    assert "passwd" in lines[0]


def test_without_the_file_the_command_names_where_the_notes_are(tmp_path):
    code, lines = changes.notes("", tmp_path / "missing.md")
    assert code == 1
    assert changes.PUBLISHED in lines[0]


def test_a_file_that_is_not_text_is_treated_as_missing(tmp_path):
    path = tmp_path / "CHANGELOG.md"
    path.write_bytes(b"\xff\xfe\x00bad")
    code, _ = changes.notes("", path)
    assert code == 1


def test_a_changelog_without_releases_says_so(tmp_path):
    path = tmp_path / "CHANGELOG.md"
    path.write_text("# Changelog\n\nnothing yet\n", encoding="utf-8")
    code, lines = changes.notes("", path)
    assert code == 1
    assert "No release" in lines[0]


def test_the_command_prints_the_notes_and_exits_0(monkeypatch, notes_file):
    monkeypatch.setattr(changes, "CHANGELOG", notes_file)
    result = CliRunner().invoke(app, ["changes", "0.1.0"])
    assert result.exit_code == 0, result.output
    assert "- First thing." in result.output


def test_the_command_exits_1_for_an_unknown_version(monkeypatch, notes_file):
    monkeypatch.setattr(changes, "CHANGELOG", notes_file)
    result = CliRunner().invoke(app, ["changes", "7.0.0"])
    assert result.exit_code == 1


def test_the_real_changelog_lists_the_running_version():
    from anka import __version__

    code, lines = changes.notes(__version__)
    assert code == 0, lines
    assert lines[0] == f"Anka Code {__version__}"
