"""git.auto_commit: commit what a request changed, leave the user's own changes alone."""

import asyncio
import subprocess
from pathlib import Path

import pytest

from anka.agent.engine import TurnReport
from anka.cli.config import ConfigManager
from anka.execution import autocommit
from anka.execution.validation import ValidationReport, ValidationStatus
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
    (root / "kept.txt").write_text("one\n", encoding="utf-8")
    (root / "mine.txt").write_text("one\n", encoding="utf-8")
    (root / "other.txt").write_text("one\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "start")
    return root


def test_only_the_changed_paths_are_committed(repo):
    dirty = autocommit.snapshot(repo)
    assert dirty == set()
    (repo / "kept.txt").write_text("two\n", encoding="utf-8")
    (repo / "new.txt").write_text("fresh\n", encoding="utf-8")
    assert autocommit.commit_turn(repo, ["kept.txt", "new.txt"], dirty, "add things") == [
        "kept.txt",
        "new.txt",
    ]
    shown = git(repo, "show", "--name-only", "--format=%s", "HEAD").split("\n")
    assert shown[0] == "Anka: add things"
    assert sorted(line for line in shown[1:] if line) == ["kept.txt", "new.txt"]
    assert git(repo, "status", "--porcelain") == ""


def test_a_file_that_was_dirty_before_stays_out(repo):
    (repo / "mine.txt").write_text("the user's own work\n", encoding="utf-8")
    dirty = autocommit.snapshot(repo)
    assert "mine.txt" in dirty
    (repo / "mine.txt").write_text("the model's edit\n", encoding="utf-8")
    (repo / "kept.txt").write_text("two\n", encoding="utf-8")
    assert autocommit.commit_turn(repo, ["mine.txt", "kept.txt"], dirty, "x") == ["kept.txt"]
    assert git(repo, "status", "--porcelain").splitlines() == [" M mine.txt"]
    assert "mine.txt" not in git(repo, "show", "--name-only", "--format=", "HEAD")


def test_staged_work_of_the_user_is_not_committed(repo):
    (repo / "other.txt").write_text("staged by hand\n", encoding="utf-8")
    git(repo, "add", "other.txt")
    dirty = autocommit.snapshot(repo)
    (repo / "kept.txt").write_text("two\n", encoding="utf-8")
    autocommit.commit_turn(repo, ["kept.txt"], dirty, "x")
    assert "other.txt" not in git(repo, "show", "--name-only", "--format=", "HEAD")
    assert "other.txt" in git(repo, "diff", "--cached", "--name-only")


def test_a_repository_hook_does_not_run_or_block(repo):
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text(f"#!/bin/sh\ntouch {repo / 'ran'}\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    (repo / "kept.txt").write_text("two\n", encoding="utf-8")
    dirty = autocommit.snapshot(repo)
    autocommit.commit_turn(repo, ["kept.txt"], dirty, "x")
    assert not (repo / "ran").exists()
    assert git(repo, "log", "--oneline").count("\n") == 1


def test_fsmonitor_of_the_repository_does_not_start_a_program(repo):
    marker = repo / "fsmonitor-ran"
    git(repo, "config", "core.fsmonitor", f"touch {marker}")
    git(repo, "status", "--porcelain")  # Plain git runs it, so the check below means something.
    assert marker.exists()
    marker.unlink()
    autocommit.snapshot(repo)
    assert not marker.exists()


def test_a_folder_inside_a_repository_is_skipped(repo):
    sub = repo / "sub"
    sub.mkdir()
    assert autocommit.snapshot(sub) is None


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
    assert Path(home).is_dir()


def _console_repo(shell):
    root = shell.root_path
    git(root, "init", "-q")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.com")
    (root / "a.txt").write_text("one\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "start")
    (root / "a.txt").write_text("two\n", encoding="utf-8")
    return root


@pytest.mark.parametrize(
    ("status", "committed"),
    [(ValidationStatus.PASSED, True), (ValidationStatus.FAILED, False)],
)
def test_the_console_commits_only_after_passed_tests(
    console_shell,  # noqa: F811
    status,
    committed,
):
    root = _console_repo(console_shell)
    report = TurnReport(changed=["a.txt"], validation=ValidationReport(status=status))
    asyncio.run(console_shell._auto_commit(report, set(), "make it two"))
    log = git(root, "log", "--format=%s").splitlines()
    assert (log[0] == "Anka: make it two") is committed
    assert (git(root, "status", "--porcelain") == "") is committed
