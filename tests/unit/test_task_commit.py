# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Commit a finished task's files: on a yes, only those files, with a message and no push."""

import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from anka.desktop import task_commit

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


class Store:
    def __init__(self, root, status="succeeded", files=("a.txt",), description="Add a file"):
        self.record = SimpleNamespace(
            status=status,
            workspace=str(root),
            description=description,
            result={"files": list(files)},
        )

    def get(self, task_id):
        return self.record


def _git(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=True
    ).stdout


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Test User")  # The repo's own identity, not the user's.
    _git(root, "config", "user.email", "test@example.invalid")
    (root / "keep.txt").write_text("base\n", encoding="utf-8")
    _git(root, "add", "keep.txt")
    _git(root, "commit", "-q", "-m", "base")
    return root


def test_the_proposal_shows_the_files_and_a_one_line_message(repo):
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    shown = task_commit.proposal(Store(repo, description="Add a file\n\nlong details"), "3")
    assert shown["files"] == ["a.txt"]
    assert shown["message"] == "Add a file"


def test_a_long_message_is_cut_between_words(repo):
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    long = "Cache the cart: " + "make the cart load from the cache and add the pricing file"
    shown = task_commit.proposal(Store(repo, description=long), "3")
    assert len(shown["message"]) <= task_commit.commit_core.MESSAGE_CHARS
    assert (
        shown["message"] == "Cache the cart: make the cart load from the cache and add the pricing"
    )


def test_files_already_committed_are_not_offered_again(repo):
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    store = Store(repo)
    task_commit.commit(store, "3", True, task_commit.proposal(store, "3"))
    with pytest.raises(ValueError, match="no changes"):
        task_commit.proposal(Store(repo), "3")


def test_a_yes_commits_only_the_task_files_and_leaves_the_rest(repo):
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    (repo / "keep.txt").write_text("changed by hand\n", encoding="utf-8")
    store = Store(repo)
    short = task_commit.commit(store, "3", True, task_commit.proposal(store, "3"))
    assert short
    assert _git(repo, "show", "--name-only", "--format=", "HEAD").split() == ["a.txt"]
    assert "keep.txt" in _git(repo, "status", "--porcelain")
    assert (
        _git(repo, "log", "-1", "--format=%an <%ae>").strip() == "Test User <test@example.invalid>"
    )
    message = _git(repo, "log", "-1", "--format=%B")
    assert "Co-Authored-By" not in message and "Claude" not in message


def test_without_a_yes_nothing_is_committed(repo):
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    store = Store(repo)
    with pytest.raises(ValueError):
        task_commit.commit(store, "3", False, task_commit.proposal(store, "3"))
    assert _git(repo, "rev-list", "--count", "HEAD").strip() == "1"


def test_a_task_that_did_not_succeed_has_nothing_to_commit(repo):
    with pytest.raises(ValueError):
        task_commit.proposal(Store(repo, status="failed"), "3")


def test_a_file_outside_the_folder_is_refused(repo):
    with pytest.raises(ValueError):
        task_commit.proposal(Store(repo, files=["../outside.txt"]), "3")
    with pytest.raises(ValueError):
        task_commit.proposal(Store(repo, files=["/etc/hosts"]), "3")


def test_what_was_shown_is_what_is_committed(repo):
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    store = Store(repo)
    shown = task_commit.proposal(store, "3")
    (repo / "a.txt").write_text("changed after the look\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not what you were shown"):
        task_commit.commit(store, "3", True, shown)
    assert _git(repo, "rev-list", "--count", "HEAD").strip() == "1"


def test_a_changed_message_or_file_list_is_refused_too(repo):
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    shown = task_commit.proposal(Store(repo, description="Add a file"), "3")
    with pytest.raises(ValueError, match="not what you were shown"):
        task_commit.commit(Store(repo, description="Other words"), "3", True, shown)
    with pytest.raises(ValueError, match="not what you were shown"):
        task_commit.commit(Store(repo, files=["a.txt", "keep.txt"]), "3", True, shown)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows allows no * in a file name")
def test_a_file_name_with_a_wildcard_is_taken_literally(repo):
    (repo / "*.txt").write_text("literal\n", encoding="utf-8")
    (repo / "keep.txt").write_text("changed by hand\n", encoding="utf-8")
    store = Store(repo, files=["*.txt"])
    task_commit.commit(store, "3", True, task_commit.proposal(store, "3"))
    assert _git(repo, "show", "--name-only", "--format=", "HEAD").split() == ["*.txt"]
    assert "keep.txt" in _git(repo, "status", "--porcelain")


def test_looking_does_not_run_a_program_the_project_names(repo, tmp_path):
    marker = tmp_path / "ran"
    _git(repo, "config", "core.fsmonitor", f"touch {marker}")
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    task_commit.proposal(Store(repo), "3")
    assert not marker.exists()


def test_a_file_with_older_changes_is_named_as_mixed(repo):
    (repo / "keep.txt").write_text("changed by hand\n", encoding="utf-8")
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    shown = task_commit.proposal(Store(repo, files=["keep.txt", "a.txt"]), "3")
    assert shown["mixed"] == ["keep.txt"]


def test_a_company_rule_that_forbids_commits_is_said_in_the_sentence(repo, monkeypatch):
    from anka.company import rules as company_rules

    monkeypatch.setattr(
        company_rules,
        "denied_here",
        lambda rule: "A company or computer rule does not allow committing.",
    )
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    with pytest.raises(ValueError, match="does not allow committing"):
        task_commit.proposal(Store(repo), "3")


def test_nothing_is_pushed():
    source = Path(task_commit.__file__).read_text(encoding="utf-8")
    assert '"push"' not in source


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in hook is a shell script")
def test_the_checks_the_person_keeps_for_commits_run_and_can_stop_it(repo):
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\necho 'a key is in a.txt' >&2\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    store = Store(repo)
    before = _git(repo, "rev-parse", "HEAD")
    with pytest.raises(ValueError, match="a key is in a.txt"):
        task_commit.commit(store, "3", True, task_commit.proposal(store, "3"))
    assert _git(repo, "rev-parse", "HEAD") == before


def test_undo_takes_back_the_newest_commit_and_keeps_the_changes(repo):
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    store = Store(repo)
    short = task_commit.commit(store, "3", True, task_commit.proposal(store, "3"))
    task_commit.uncommit(store, "3", short)
    assert _git(repo, "log", "-1", "--format=%s").strip() == "base"
    assert (repo / "a.txt").read_text(encoding="utf-8") == "x\n"
    assert "a.txt" in _git(repo, "status", "--porcelain")


def test_undo_is_refused_once_another_commit_came_after(repo):
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    store = Store(repo)
    short = task_commit.commit(store, "3", True, task_commit.proposal(store, "3"))
    (repo / "b.txt").write_text("y\n", encoding="utf-8")
    _git(repo, "add", "b.txt")
    _git(repo, "commit", "-q", "-m", "later work")
    with pytest.raises(ValueError, match="no longer the newest"):
        task_commit.uncommit(store, "3", short)
    assert _git(repo, "log", "-1", "--format=%s").strip() == "later work"


def test_undo_is_refused_for_a_newest_commit_that_is_not_the_task(repo):
    head = _git(repo, "rev-parse", "--short", "HEAD").strip()
    with pytest.raises(ValueError, match="no longer the newest"):
        task_commit.uncommit(Store(repo), "3", head)
    assert _git(repo, "log", "-1", "--format=%s").strip() == "base"
