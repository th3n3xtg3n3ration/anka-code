# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Consoles in their own Git worktree: making, re-entering, finishing and removing them."""

import shutil
import subprocess

import pytest
from typer.testing import CliRunner

from anka.cli import language, worktree
from anka.cli.main import _worktree_names, app
from anka.cli.worktree import WorktreeError
from anka.execution.isolation import run_isolated
from anka.workspace import config_root
from tests.unit.test_agent import needs_commands

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def git(folder, *args):
    result = subprocess.run(
        ["git", "-c", "user.email=tester", "-c", "user.name=Tester",
         "-c", "commit.gpgsign=false", *args],
        cwd=str(folder), capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def never(_name):
    raise AssertionError("the user was asked")


def yes(_name):
    return True


def no(_name):
    return False


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A repository with one commit, and the per-user data folder moved into the test."""
    data = tmp_path / "data"
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    monkeypatch.setenv("LOCALAPPDATA", str(data))
    folder = tmp_path / "project"
    folder.mkdir()
    git(folder, "init", "-q")
    (folder / "app.py").write_text("print('hi')\n", encoding="utf-8")
    git(folder, "add", "app.py")
    git(folder, "commit", "-q", "-m", "first")
    return folder.resolve()


def head(folder):
    return git(folder, "rev-parse", "HEAD")


def branches(folder):
    return git(folder, "branch", "--format=%(refname:short)").split()


def test_start_makes_a_worktree_on_a_new_branch_from_head(project):
    session = worktree.start(project, "alpha")

    assert session.branch == "anka/alpha"
    assert session.base == head(project)
    assert session.path.is_dir() and (session.path / "app.py").is_file()
    assert session.main == project
    assert "anka/alpha" in branches(project)
    assert git(session.path, "rev-parse", "--abbrev-ref", "HEAD") == "anka/alpha"


def test_worktree_is_outside_the_repository_and_the_settings_folder(project):
    session = worktree.start(project, "outside")

    assert project not in session.path.parents
    assert session.path.parent.resolve() != project
    # The sandbox hides the settings folder from commands, so a worktree there could not work.
    assert config_root().resolve() not in session.path.resolve().parents
    assert "Library" not in session.path.parts


def test_uncommitted_changes_of_the_main_folder_are_not_in_the_worktree(project):
    (project / "app.py").write_text("changed\n", encoding="utf-8")
    session = worktree.start(project, "clean")

    assert (session.path / "app.py").read_text(encoding="utf-8") == "print('hi')\n"
    assert (project / "app.py").read_text(encoding="utf-8") == "changed\n"


def test_generated_name_is_readable_and_valid(project):
    session = worktree.start(project)

    assert session.name.count("-") == 2
    assert worktree.NAME.fullmatch(session.name)
    assert session.branch == f"anka/{session.name}"


def test_same_name_again_re_enters_the_same_worktree(project):
    first = worktree.start(project, "again")
    (project / "other.txt").write_text("x", encoding="utf-8")
    second = worktree.start(project, "again")

    assert second.path == first.path
    assert second.base == first.base


def test_a_second_name_makes_a_second_worktree(project):
    one = worktree.start(project, "one")
    two = worktree.start(project, "two")

    assert one.path != two.path
    assert {"anka/one", "anka/two"} <= set(branches(project))


@pytest.mark.parametrize(
    "name",
    ["../escape", "a/b", "a b", "-x", "_x", "x.y", "..", "con", "NUL", "x" * 41, "é"],
)
def test_invalid_names_are_refused_before_git_runs(project, name):
    with pytest.raises(WorktreeError, match="letters, digits"):
        worktree.start(project, name)
    assert not any(branch.startswith("anka/") for branch in branches(project))


def test_outside_a_repository_is_a_clear_error(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    folder = tmp_path / "plain"
    folder.mkdir()
    with pytest.raises(WorktreeError, match="not inside a Git repository"):
        worktree.start(folder, "x")


def test_a_repository_without_a_commit_is_a_clear_error(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    folder = tmp_path / "empty"
    folder.mkdir()
    git(folder, "init", "-q")
    with pytest.raises(WorktreeError, match="no commit yet"):
        worktree.start(folder, "x")


def test_a_detached_head_is_a_clear_error(project):
    git(project, "checkout", "-q", "--detach")
    with pytest.raises(WorktreeError, match="detached"):
        worktree.start(project, "x")


def test_branch_checked_out_in_the_main_folder_is_a_clear_error(project):
    git(project, "checkout", "-q", "-b", "anka/busy")
    with pytest.raises(WorktreeError, match="checked out in"):
        worktree.start(project, "busy")


def test_existing_folder_that_is_not_a_worktree_is_refused(project):
    home = worktree.data_root() / worktree._home(project).name
    (home / "taken").mkdir(parents=True)
    with pytest.raises(WorktreeError, match="not a worktree of this project"):
        worktree.start(project, "taken")


def test_existing_branch_is_used_from_its_own_commit(project):
    git(project, "branch", "anka/old")
    (project / "later.txt").write_text("x", encoding="utf-8")
    git(project, "add", "later.txt")
    git(project, "commit", "-q", "-m", "later")

    session = worktree.start(project, "old")

    assert session.base == git(project, "rev-parse", "anka/old")
    assert session.base != head(project)


def test_console_in_a_subfolder_starts_in_the_same_subfolder(project):
    (project / "sub").mkdir()
    (project / "sub" / "x.txt").write_text("x", encoding="utf-8")
    git(project, "add", "sub/x.txt")
    git(project, "commit", "-q", "-m", "sub")

    session = worktree.start(project / "sub", "deep")

    assert session.folder == session.path / "sub"


def test_finish_removes_a_worktree_where_nothing_changed(project):
    session = worktree.start(project, "quiet")
    outcome = worktree.finish(session)

    assert outcome.removed
    assert not session.path.exists()
    assert "anka/quiet" not in branches(project)
    assert not (session.path.parent / "quiet.base").exists()


def test_finish_keeps_uncommitted_changes(project):
    session = worktree.start(project, "dirty")
    (session.path / "new.txt").write_text("work\n", encoding="utf-8")

    outcome = worktree.finish(session)

    assert not outcome.removed
    assert (session.path / "new.txt").read_text(encoding="utf-8") == "work\n"
    assert "anka/dirty" in branches(project)
    assert "uncommitted or ignored files" in outcome.reasons


def test_finish_keeps_ignored_files_too(project):
    session = worktree.start(project, "ignored")
    (session.path / ".gitignore").write_text("secret.env\n", encoding="utf-8")
    git(session.path, "add", ".gitignore")
    git(session.path, "commit", "-q", "-m", "ignore")
    (session.path / "secret.env").write_text("KEY=1\n", encoding="utf-8")

    outcome = worktree.finish(session)

    assert not outcome.removed
    assert (session.path / "secret.env").exists()


def test_finish_keeps_commits_made_in_the_worktree(project):
    session = worktree.start(project, "committed")
    (session.path / "feature.txt").write_text("f\n", encoding="utf-8")
    git(session.path, "add", "feature.txt")
    git(session.path, "commit", "-q", "-m", "feature")

    outcome = worktree.finish(session)

    assert not outcome.removed
    assert "commits on its branch" in outcome.reasons
    assert session.path.exists()
    assert "anka/committed" in branches(project)


def test_finish_keeps_a_worktree_whose_start_is_unknown(project):
    session = worktree.start(project, "unknown")
    (session.path.parent / "unknown.base").unlink()
    fresh = worktree.Session("unknown", session.branch, session.path, session.folder, project, "")

    outcome = worktree.finish(fresh)

    assert not outcome.removed
    assert session.path.exists()


def test_finish_when_the_folder_is_gone_keeps_the_branch(project):
    session = worktree.start(project, "gone")
    shutil.rmtree(session.path)

    outcome = worktree.finish(session)

    assert not outcome.removed
    assert "anka/gone" in branches(project)


def test_list_shows_only_worktrees_anka_made(project, tmp_path):
    worktree.start(project, "mine")
    git(project, "worktree", "add", "-q", "-b", "anka/foreign", str(tmp_path / "foreign"), "HEAD")

    names = [name for name, _branch, _folder, _changed in worktree.listing(project)]

    assert names == ["mine"]


def test_list_says_which_worktrees_have_changes(project):
    session = worktree.start(project, "busy")
    worktree.start(project, "calm")
    (session.path / "x.txt").write_text("x", encoding="utf-8")

    changed = {name: flag for name, _b, _f, flag in worktree.listing(project)}

    assert changed == {"busy": True, "calm": False}


def test_remove_refuses_uncommitted_changes(project):
    session = worktree.start(project, "keep")
    (session.path / "x.txt").write_text("x", encoding="utf-8")

    with pytest.raises(WorktreeError, match="uncommitted or ignored files"):
        worktree.remove(project, "keep", never)
    assert session.path.exists()


def test_remove_refuses_commits_that_are_not_merged(project):
    session = worktree.start(project, "unmerged")
    (session.path / "x.txt").write_text("x", encoding="utf-8")
    git(session.path, "add", "x.txt")
    git(session.path, "commit", "-q", "-m", "x")

    with pytest.raises(WorktreeError, match="not merged"):
        worktree.remove(project, "unmerged", never)
    assert session.path.exists()
    assert "anka/unmerged" in branches(project)


def test_remove_asks_before_removing(project):
    session = worktree.start(project, "asked")

    assert worktree.remove(project, "asked", no) is False
    assert session.path.exists()

    assert worktree.remove(project, "asked", yes) is True
    assert not session.path.exists()
    assert "anka/asked" not in branches(project)


def test_remove_allows_commits_already_merged_into_the_main_folder(project):
    session = worktree.start(project, "merged")
    (session.path / "x.txt").write_text("x", encoding="utf-8")
    git(session.path, "add", "x.txt")
    git(session.path, "commit", "-q", "-m", "x")
    git(project, "merge", "-q", "--ff-only", "anka/merged")

    assert worktree.remove(project, "merged", yes) is True
    assert (project / "x.txt").exists()


def test_remove_never_touches_a_worktree_anka_did_not_make(project, tmp_path):
    foreign = tmp_path / "foreign"
    git(project, "worktree", "add", "-q", "-b", "anka/foreign", str(foreign), "HEAD")

    with pytest.raises(WorktreeError, match="was made by Anka"):
        worktree.remove(project, "foreign", yes)
    assert foreign.exists()


def test_remove_never_touches_a_branch_of_another_name(project):
    session = worktree.start(project, "exact")
    with pytest.raises(WorktreeError, match="was made by Anka"):
        worktree.remove(project, "exac", yes)
    assert session.path.exists()


def test_argv_gives_a_bare_worktree_flag_an_empty_name():
    assert _worktree_names(["--worktree"]) == ["--worktree", ""]
    assert _worktree_names(["-w", "--continue"]) == ["-w", "", "--continue"]
    assert _worktree_names(["-w", "mine"]) == ["-w", "mine"]
    assert _worktree_names(["--worktree=mine"]) == ["--worktree=mine"]
    assert _worktree_names(["-w", "run"]) == ["-w", "", "run"]  # A command, not a name.


def test_argv_leaves_the_options_of_a_command_alone():
    assert _worktree_names(["work", "-w"]) == ["work", "-w"]
    assert _worktree_names(["-w", "mine", "work", "--watch", "-w"]) == [
        "-w",
        "mine",
        "work",
        "--watch",
        "-w",
    ]


def test_console_worktree_flag_with_a_command_is_refused(project, monkeypatch):
    monkeypatch.chdir(project)
    result = CliRunner().invoke(app, ["--worktree", "x", "config"])
    assert result.exit_code != 0
    assert "only works with the console" in result.output


def test_worktree_list_command_says_when_there_are_none(project, monkeypatch):
    monkeypatch.chdir(project)
    result = CliRunner().invoke(app, ["worktree", "list"])
    assert result.exit_code == 0, result.output
    assert "No worktrees were made for this project" in result.output


def test_worktree_remove_command_refuses_a_name_it_did_not_make(project, monkeypatch):
    monkeypatch.chdir(project)
    result = CliRunner().invoke(app, ["worktree", "remove", "nothing"])
    assert result.exit_code == 1
    assert "was made by Anka" in result.output


@needs_commands
def test_sandboxed_commands_can_read_a_worktree(project, tmp_path):
    session = worktree.start(project, "readable")
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    result = run_isolated(["cat", "app.py"], session.path, scratch, 30)

    assert result.returncode == 0
    assert "print('hi')" in result.output


def test_commits_of_a_branch_without_a_folder_survive_a_visit_that_changes_nothing(project):
    session = worktree.start(project, "work")
    (session.path / "new.py").write_text("x = 1\n", encoding="utf-8")
    git(session.path, "add", "new.py")
    git(session.path, "commit", "-q", "-m", "work")
    tip = head(session.path)
    git(project, "worktree", "remove", str(session.path))
    again = worktree.start(project, "work")
    assert head(again.path) == tip
    outcome = worktree.finish(again)
    assert not outcome.removed and outcome.reasons == ("commits on its branch",)
    assert git(project, "rev-parse", "anka/work") == tip


def test_a_folder_deleted_by_hand_is_made_again_from_its_branch(project):
    session = worktree.start(project, "work")
    shutil.rmtree(session.path)
    again = worktree.start(project, "work")
    assert (again.path / "app.py").is_file()
    shutil.rmtree(again.path)
    assert worktree.remove(project, "work", yes)
    assert "anka/work" not in branches(project)


def test_caches_do_not_keep_a_worktree(project):
    (project / ".gitignore").write_text("__pycache__/\n.env\n", encoding="utf-8")
    git(project, "add", ".gitignore")
    git(project, "commit", "-q", "-m", "ignore")
    session = worktree.start(project, "work")
    (session.path / "a b" / "__pycache__").mkdir(parents=True)
    (session.path / "a b" / "__pycache__" / "x.pyc").write_bytes(b"x")
    assert worktree.finish(session).removed


def test_the_console_speaks_the_language_of_the_user_from_the_first_line(project, monkeypatch):
    monkeypatch.chdir(project)
    monkeypatch.setenv("ANKA_LANG", "tr")
    monkeypatch.setattr("anka.cli.main.run_interactive_shell", lambda _resume=False: None)
    try:
        shown = CliRunner().invoke(app, ["--worktree", "work"]).output
        listed = CliRunner().invoke(app, ["worktree", "list"]).output
    finally:
        language.use("en")
    assert "Klasör" in shown and "Working in" not in shown
    assert "worktree oluşturulmamış" in listed
