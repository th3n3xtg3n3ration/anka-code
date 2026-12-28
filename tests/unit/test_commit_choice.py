# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Asking once whether each finished task is committed; the answer is kept in the user's config."""

import asyncio
import json

import pytest

from anka.agent.engine import TurnReport
from anka.execution import autocommit
from anka.execution.validation import ValidationReport, ValidationStatus
from tests.unit.test_autocommit import _console_repo, git
from tests.unit.test_console import console_shell  # noqa: F401


@pytest.fixture
def config_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    return home


def test_the_answer_is_kept_for_its_project_only(tmp_path, config_home):
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    assert autocommit.saved_choice(one) is None
    autocommit.save_choice(one, autocommit.YES)
    assert autocommit.saved_choice(one) == autocommit.YES
    assert autocommit.saved_choice(two) is None


def test_the_answer_is_kept_in_the_user_config_not_in_the_project(tmp_path, config_home):
    project = tmp_path / "project"
    project.mkdir()
    autocommit.save_choice(project, autocommit.NEVER)
    assert list(project.iterdir()) == []
    stored = json.loads((config_home / autocommit.CHOICE_FILE).read_text(encoding="utf-8"))
    assert list(stored.values()) == [autocommit.NEVER]


def test_only_yes_or_never_is_kept(tmp_path, config_home):
    with pytest.raises(ValueError):
        autocommit.save_choice(tmp_path, "maybe")


def test_a_broken_answer_file_counts_as_undecided(tmp_path, config_home):
    (config_home / autocommit.CHOICE_FILE).write_text("[1, 2", encoding="utf-8")
    assert autocommit.saved_choice(tmp_path) is None


def test_yes_commits_this_task(console_shell, config_home, monkeypatch):  # noqa: F811
    root = _console_repo(console_shell, dirty=False)
    asked = []

    async def choose(question, options, default=""):
        asked.append(question)
        return "yes"

    monkeypatch.setattr(console_shell.screen, "choose_async", choose)
    start = autocommit.start(root)
    (root / "a.txt").write_text("two\n", encoding="utf-8")
    report = TurnReport(
        changed=["a.txt"], validation=ValidationReport(status=ValidationStatus.PASSED)
    )
    asyncio.run(console_shell._ask_auto_commit(report, start, "make it two"))
    assert asked == ["Commit at the end of each task?"]
    assert autocommit.saved_choice(root) == autocommit.YES
    assert console_shell._commits_here()
    assert not console_shell._commit_undecided()
    asyncio.run(console_shell._auto_commit(report, start, "make it two"))
    assert git(root, "log", "-1", "--format=%s").strip() == "Anka: make it two"


def test_never_is_kept(console_shell, config_home, monkeypatch):  # noqa: F811
    root = _console_repo(console_shell, dirty=False)

    async def choose(question, options, default=""):
        return "never"

    monkeypatch.setattr(console_shell.screen, "choose_async", choose)
    start = autocommit.start(root)
    (root / "a.txt").write_text("two\n", encoding="utf-8")
    report = TurnReport(
        changed=["a.txt"], validation=ValidationReport(status=ValidationStatus.PASSED)
    )
    asyncio.run(console_shell._ask_auto_commit(report, start, "make it two"))
    assert autocommit.saved_choice(root) == autocommit.NEVER
    assert not console_shell._commits_here()
    assert not console_shell._commit_undecided()


def test_no_asks_again_only_in_a_later_session(console_shell, config_home, monkeypatch):  # noqa: F811
    root = _console_repo(console_shell, dirty=False)

    async def choose(question, options, default=""):
        return ""

    monkeypatch.setattr(console_shell.screen, "choose_async", choose)
    start = autocommit.start(root)
    (root / "a.txt").write_text("two\n", encoding="utf-8")
    report = TurnReport(
        changed=["a.txt"], validation=ValidationReport(status=ValidationStatus.PASSED)
    )
    asyncio.run(console_shell._ask_auto_commit(report, start, "make it two"))
    assert autocommit.saved_choice(root) is None
    assert console_shell._commit_undecided() is False  # This session: not again.
    assert git(root, "status", "--porcelain").strip() == "M a.txt"


def test_no_question_after_failed_tests(console_shell, config_home, monkeypatch):  # noqa: F811
    root = _console_repo(console_shell, dirty=False)

    async def choose(question, options, default=""):
        raise AssertionError("must not be asked")

    monkeypatch.setattr(console_shell.screen, "choose_async", choose)
    start = autocommit.start(root)
    (root / "a.txt").write_text("two\n", encoding="utf-8")
    report = TurnReport(
        changed=["a.txt"], validation=ValidationReport(status=ValidationStatus.FAILED)
    )
    asyncio.run(console_shell._ask_auto_commit(report, start, "make it two"))
    assert autocommit.saved_choice(root) is None


def test_a_change_the_user_made_by_hand_is_not_committed(console_shell, config_home, monkeypatch):  # noqa: F811
    root = _console_repo(console_shell, dirty=True)  # a.txt is the user's own edit already.

    async def choose(question, options, default=""):
        return "yes"

    monkeypatch.setattr(console_shell.screen, "choose_async", choose)
    start = autocommit.start(root)
    (root / "b.txt").write_text("new\n", encoding="utf-8")
    report = TurnReport(
        changed=["a.txt", "b.txt"], validation=ValidationReport(status=ValidationStatus.PASSED)
    )
    asyncio.run(console_shell._ask_auto_commit(report, start, "add b"))
    asyncio.run(console_shell._auto_commit(report, start, "add b"))
    assert git(root, "show", "--name-only", "--format=", "HEAD").split() == ["b.txt"]
    assert "a.txt" in git(root, "status", "--porcelain")


def test_work_with_nobody_there_is_not_asked(console_shell, config_home):  # noqa: F811
    _console_repo(console_shell, dirty=False)
    assert console_shell._commit_undecided()
    console_shell._turn_unattended = True  # A timer or a queued task: nobody would answer.
    assert not console_shell._commit_undecided()
