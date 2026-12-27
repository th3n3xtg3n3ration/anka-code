# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The standing overview: made from names, checked against the project, never a copy of text."""

import json
import os

import pytest

from anka.agent import overview
from anka.agent.overview import MARK, OVERVIEW_NAME, build, status, write
from tests.unit.test_console import console_shell  # noqa: F401


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_text("print('hi')\n", encoding="utf-8")
    (root / "README.md").write_text("# Demo\n", encoding="utf-8")
    (root / "package.json").write_text(
        json.dumps({"scripts": {"test": "jest", "lint": "eslint", "build": "tsc"}}),
        encoding="utf-8",
    )
    (root / "Makefile").write_text("check:\n\techo\ntest:\n\techo\n", encoding="utf-8")
    return root


def test_the_overview_names_files_manifests_and_commands(project):
    text, digest = build(project, now=0)
    assert "- src" in text and "- README.md" in text
    assert "- .py: 1" in text
    assert "- package.json" in text and "- Makefile" in text
    assert "npm run test" in text and "npm run build" in text and "npm run lint" not in text
    assert "make test" in text and "make check" in text
    assert text.startswith(f"{MARK}{digest} -->")


def test_no_text_of_a_file_is_copied_into_it(project):
    (project / ".env.local").write_text("TOKEN=sk-secret-value\n", encoding="utf-8")
    (project / "notes.txt").write_text("the password is hunter2\n", encoding="utf-8")
    text, _digest = build(project)
    assert "sk-secret-value" not in text and "hunter2" not in text
    assert "print('hi')" not in text


def test_links_and_hidden_folders_are_left_out(project):
    os.symlink(project / "README.md", project / "link.md")
    (project / ".git").mkdir()
    (project / ".git" / "config").write_text("x", encoding="utf-8")
    text, _digest = build(project)
    assert "link.md" not in text and ".git" not in text


def test_the_fingerprint_is_the_same_until_the_files_change(project):
    _text, first = build(project)
    _text, again = build(project)
    assert first == again
    (project / "new.py").write_text("x = 1\n", encoding="utf-8")
    _text, changed = build(project)
    assert changed != first


def test_a_written_overview_is_current_until_the_project_changes(project):
    text, _digest = build(project)
    write(project, text)
    assert status(project) == "current"
    (project / "src" / "more.py").write_text("y\n", encoding="utf-8")
    assert status(project) == "old"


def test_a_missing_overview_is_said_to_be_missing(project):
    assert status(project) == "missing"


def test_a_file_that_anka_did_not_make_is_never_replaced(project):
    (project / OVERVIEW_NAME).write_text("My own notes\n", encoding="utf-8")
    assert status(project) == "foreign"
    text, _digest = build(project)
    with pytest.raises(ValueError, match="not an overview Anka made"):
        write(project, text)
    assert (project / OVERVIEW_NAME).read_text(encoding="utf-8") == "My own notes\n"


def test_a_link_under_the_overview_name_is_not_replaced(project, tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("keep\n", encoding="utf-8")
    os.symlink(outside, project / OVERVIEW_NAME)
    text, _digest = build(project)
    with pytest.raises(ValueError, match="link"):
        write(project, text)
    assert outside.read_text(encoding="utf-8") == "keep\n"


def test_a_stop_while_writing_keeps_the_old_overview(project, monkeypatch):
    text, _digest = build(project)
    write(project, text)
    before = (project / OVERVIEW_NAME).read_bytes()

    def broken(path, data):
        raise OSError("disk full")

    monkeypatch.setattr(overview, "atomic_write", broken)
    with pytest.raises(OSError):
        write(project, "new text\n")
    assert (project / OVERVIEW_NAME).read_bytes() == before


def test_the_overview_command_asks_before_writing(console_shell, monkeypatch):  # noqa: F811
    root = console_shell.root_path
    (root / "app.py").write_text("x\n", encoding="utf-8")
    answers = []

    async def no(question):
        answers.append(question)
        return False

    monkeypatch.setattr(console_shell, "_yes", no)
    console_shell.run("/overview")
    assert not (root / OVERVIEW_NAME).exists() and OVERVIEW_NAME in answers[0]

    async def yes(question):
        return True

    monkeypatch.setattr(console_shell, "_yes", yes)
    assert "Written" in console_shell.run("/overview")
    assert "The overview is current." in console_shell.run("/overview check")
    (root / "more.txt").write_text("y\n", encoding="utf-8")
    assert "is old" in console_shell.run("/overview check")


def test_the_overview_command_refuses_extra_words(console_shell):  # noqa: F811
    with pytest.raises(RuntimeError, match="Usage"):
        console_shell.run("/overview now")
