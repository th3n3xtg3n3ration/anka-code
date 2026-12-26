# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""git.auto_commit: commit what a request changed, leave the user's own changes alone."""

import asyncio
import subprocess
import sys

import pytest

from anka.agent.engine import TurnReport
from anka.cli.config import ConfigManager
from anka.execution import autocommit
from anka.execution.validation import ValidationReport, ValidationStatus, WorkspaceValidator
from tests.scripted import ScriptedGateway, call
from tests.unit.test_agent import needs_sandbox
from tests.unit.test_console import console_shell  # noqa: F401


def git(root, *arguments):
    return subprocess.run(
        ["git", *arguments], cwd=root, capture_output=True, text=True, check=True
    ).stdout


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.com")
    for name in ("kept.txt", "mine.txt", "other.txt"):
        (root / name).write_text("one\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "start")
    return root


def committed_names(root):
    return set(git(root, "show", "--name-only", "--format=", "HEAD").split())


def test_only_the_changed_paths_are_committed(repo):
    started = autocommit.start(repo)
    assert started.dirty == set()
    (repo / "kept.txt").write_text("two\n", encoding="utf-8")
    (repo / "new.txt").write_text("fresh\n", encoding="utf-8")
    result = autocommit.commit_turn(repo, ["kept.txt", "new.txt"], started.dirty, [], "add things")
    assert result == autocommit.Result(["kept.txt", "new.txt"], [])
    assert git(repo, "log", "-1", "--format=%s").strip() == "Anka: add things"
    assert committed_names(repo) == {"kept.txt", "new.txt"}
    assert git(repo, "status", "--porcelain") == ""


def test_a_file_that_was_dirty_before_stays_out(repo):
    (repo / "mine.txt").write_text("the user's own work\n", encoding="utf-8")
    started = autocommit.start(repo)
    assert "mine.txt" in started.dirty
    (repo / "mine.txt").write_text("the model's edit\n", encoding="utf-8")
    (repo / "kept.txt").write_text("two\n", encoding="utf-8")
    result = autocommit.commit_turn(repo, ["mine.txt", "kept.txt"], started.dirty, [], "x")
    assert result.committed == ["kept.txt"]
    assert git(repo, "status", "--porcelain").splitlines() == [" M mine.txt"]
    assert "mine.txt" not in committed_names(repo)


def test_staged_work_of_the_user_is_not_committed(repo):
    (repo / "other.txt").write_text("staged by hand\n", encoding="utf-8")
    git(repo, "add", "other.txt")
    started = autocommit.start(repo)
    (repo / "kept.txt").write_text("two\n", encoding="utf-8")
    autocommit.commit_turn(repo, ["kept.txt"], started.dirty, [], "x")
    assert "other.txt" not in committed_names(repo)
    assert "other.txt" in git(repo, "diff", "--cached", "--name-only")


def test_a_file_someone_else_saved_during_the_request_is_left_out(repo):
    started = autocommit.start(repo)
    (repo / "kept.txt").write_text("the model\n", encoding="utf-8")
    (repo / "other.txt").write_text("the model too\n", encoding="utf-8")
    result = autocommit.commit_turn(
        repo, ["kept.txt", "other.txt"], started.dirty, ["other.txt"], "x"
    )
    assert result == autocommit.Result(["kept.txt"], ["other.txt"])
    assert committed_names(repo) == {"kept.txt"}


def test_an_ignored_new_file_is_left_out_and_the_rest_still_commits(repo):
    (repo / ".gitignore").write_text("*.log\n", encoding="utf-8")
    git(repo, "add", ".gitignore")
    git(repo, "commit", "-q", "-m", "ignore logs")
    started = autocommit.start(repo)
    (repo / "kept.txt").write_text("two\n", encoding="utf-8")
    (repo / "run.log").write_text("noise\n", encoding="utf-8")
    result = autocommit.commit_turn(repo, ["kept.txt", "run.log"], started.dirty, [], "x")
    assert result == autocommit.Result(["kept.txt"], ["run.log"])
    assert committed_names(repo) == {"kept.txt"}


def test_a_repository_hook_does_not_run_or_block(repo):
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text(f"#!/bin/sh\ntouch {repo / 'ran'}\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    started = autocommit.start(repo)
    (repo / "kept.txt").write_text("two\n", encoding="utf-8")
    autocommit.commit_turn(repo, ["kept.txt"], started.dirty, [], "x")
    assert not (repo / "ran").exists()
    assert git(repo, "log", "--oneline").count("\n") == 2


def test_fsmonitor_of_the_repository_does_not_start_a_program(repo):
    marker = repo / "fsmonitor-ran"
    git(repo, "config", "core.fsmonitor", f"touch {marker.as_posix()}")
    git(repo, "status", "--porcelain")  # Plain git runs it, so the check below means something.
    assert marker.exists()
    marker.unlink()
    autocommit.start(repo)
    assert not marker.exists()


@pytest.mark.parametrize(
    "setting",
    [
        "filter.big.clean",
        "filter.big.process",
        "gpg.program",
        "gpg.ssh.program",
    ],
)
def test_a_repository_with_its_own_programs_is_refused_before_anything_runs(repo, setting):
    marker = repo / "program-ran"
    git(repo, "config", setting, f"touch {marker.as_posix()}")
    (repo / "kept.txt").write_text("two\n", encoding="utf-8")
    started = autocommit.start(repo)
    assert started.dirty is None
    assert started.refused == [setting]
    with pytest.raises(autocommit.Refused):
        autocommit.commit_turn(repo, ["kept.txt"], set(), [], "x")
    assert not marker.exists()
    assert git(repo, "log", "-1", "--format=%s").strip() == "start"


def test_a_folder_inside_a_repository_is_skipped(repo):
    sub = repo / "sub"
    sub.mkdir()
    assert autocommit.start(sub).dirty is None


def test_the_setting_is_off_by_default_and_not_taken_from_the_project(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "home"))
    project = tmp_path / "project"
    project.mkdir()
    assert ConfigManager(workspace_path=project).load_config().git.auto_commit is False
    (project / ".anka.yaml").write_text("git:\n  auto_commit: true\n", encoding="utf-8")
    assert ConfigManager(workspace_path=project).load_config().git.auto_commit is False


def test_the_user_can_turn_it_on(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    (home / "anka.yaml").write_text("git:\n  auto_commit: true\n", encoding="utf-8")
    assert ConfigManager(workspace_path=tmp_path).load_config().git.auto_commit is True


def _console_repo(shell, dirty=True):
    root = shell.root_path
    git(root, "init", "-q")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.com")
    (root / "a.txt").write_text("one\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "start")
    if dirty:
        (root / "a.txt").write_text("two\n", encoding="utf-8")  # The user's own edit.
    return root


@pytest.mark.parametrize(
    ("status", "committed"),
    [(ValidationStatus.PASSED, True), (ValidationStatus.FAILED, False)],
)
def test_the_console_commits_only_after_passed_tests(console_shell, status, committed):  # noqa: F811
    root = _console_repo(console_shell, dirty=False)
    start = autocommit.start(root)  # Before the change, as the console takes it.
    (root / "a.txt").write_text("two\n", encoding="utf-8")
    report = TurnReport(changed=["a.txt"], validation=ValidationReport(status=status))
    asyncio.run(console_shell._auto_commit(report, start, "make it two"))
    log = git(root, "log", "--format=%s").splitlines()
    assert (log[0] == "Anka: make it two") is committed
    assert (git(root, "status", "--porcelain") == "") is committed


@needs_sandbox  # Without one the tests do not run, so nothing is committed.
def test_a_full_console_turn_with_real_tests_commits_its_change(console_shell):  # noqa: F811
    root = _console_repo(console_shell)
    console_shell.cfg.git.auto_commit = True
    console_shell.state.mode = "auto"
    console_shell.agent.validator = WorkspaceValidator(
        root, commands=[f"{sys.executable} -c pass"], timeout_seconds=60
    )
    console_shell.agent.gateway = ScriptedGateway(
        [call("write_file", path="b.txt", content="new\n")],
        "Done.",
    )
    console_shell.run("make b")
    assert git(root, "log", "-1", "--format=%s").strip() == "Anka: make b"
    assert committed_names(root) == {"b.txt"}
    assert git(root, "status", "--porcelain").splitlines() == [" M a.txt"]
