"""Copies brought together: tried on one result, put in the main folder, undone, removed."""

import shutil
import subprocess

import pytest

from anka.cli import worktree
from anka.cli.together import bring_in, check, remove_brought
from anka.cli.worktree import WorktreeError
from anka.execution.checkpoint import CheckpointStore
from anka.execution.isolation import isolation_available

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
needs_sandbox = pytest.mark.skipif(not isolation_available(), reason="no sandbox")

APP = "def total(items):\n    return sum(items)\n\n\ndef count(items):\n    return len(items)\n"
TEST = "from app import total\n\n\ndef test_total():\n    assert total([1, 2]) == 3\n"
# Each copy adds one file under plugins/, and the test allows at most one of them.
PLUGIN_TEST = (
    "import glob\n\n\ndef test_one_plugin_at_most():\n"
    "    assert len(glob.glob('plugins/*.py')) <= 1\n"
)


def git(folder, *args):
    result = subprocess.run(
        ["git", "-c", "user.email=tester", "-c", "user.name=Tester",
         "-c", "commit.gpgsign=false", *args],
        cwd=str(folder), capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def write(folder, relative, text):
    path = folder / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A repository with tests, and the per-user data folder moved into the test."""
    data = tmp_path / "data"
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    monkeypatch.setenv("LOCALAPPDATA", str(data))
    folder = tmp_path / "project"
    folder.mkdir()
    git(folder, "init", "-q")
    write(folder, "app.py", APP)
    write(folder, "tests/test_app.py", TEST)
    write(folder, "tests/test_plugins.py", PLUGIN_TEST)
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "first")
    return folder.resolve()


def copy_of(project, name):
    return worktree.start(project, name).path


def test_a_copy_is_read_without_touching_its_files_or_index(project):
    copy = copy_of(project, "reader")
    write(copy, "app.py", APP + "\nX = 1\n")
    before = git(copy, "status", "--porcelain")

    result = check(project, ["reader"], run_tests=False)

    assert [item.name for item in result.copies] == ["reader"]
    assert result.copies[0].files == ("app.py",)
    assert git(copy, "status", "--porcelain") == before
    assert (copy / "app.py").read_text(encoding="utf-8").endswith("X = 1\n")


def test_two_copies_that_change_the_same_function_are_named(project):
    write(copy_of(project, "one"), "app.py", APP.replace("sum(items)", "sum(items) + 0"))
    write(copy_of(project, "two"), "app.py", APP.replace("sum(items)", "sum(items) * 1"))

    result = check(project, run_tests=False)

    assert any("one and two both change total in app.py" in line for line in result.overlaps)


def test_a_clean_pair_goes_in_in_order_and_the_trial_leaves_no_folder(project):
    write(copy_of(project, "tax"), "tax.py", "RATE = 0.1\n")
    write(copy_of(project, "tests"), "tests/test_tax.py", "from tax import RATE\n")

    result = check(project, run_tests=False)

    assert result.included == ["tax", "tests"]
    assert all(verdict.clean for verdict in result.alone.values())
    assert not list((worktree._home(project)).glob("trial-*"))
    assert git(project, "worktree", "list").count("\n") == 2


@needs_sandbox
def test_tests_fail_only_together_and_both_copies_are_named(project):
    write(copy_of(project, "alpha"), "plugins/alpha.py", "A = 1\n")
    write(copy_of(project, "beta"), "plugins/beta.py", "B = 1\n")

    result = check(project)

    assert result.included == ["alpha", "beta"]
    assert result.tests is not None and result.tests.status.value == "failed"
    assert result.culprits == ["alpha", "beta"]  # Leaving either one out makes them pass.
    with pytest.raises(WorktreeError, match="Together these tests fail"):
        bring_in(project, ["alpha", "beta"])
    assert not (project / "plugins").exists()


@needs_sandbox
def test_one_copy_that_breaks_the_tests_is_named_as_the_culprit(project):
    write(copy_of(project, "good"), "tax.py", "RATE = 0.1\n")
    write(copy_of(project, "bad"), "tests/test_app.py", "def test_total():\n    assert 0\n")

    result = check(project)

    assert result.included == ["bad", "good"]  # Without names: in the order of their names.
    assert result.culprits == ["bad"]


def test_a_conflict_is_named_and_the_copy_is_left_out(project):
    write(copy_of(project, "first"), "app.py", APP.replace("sum(items)", "max(items)"))
    write(copy_of(project, "second"), "app.py", APP.replace("sum(items)", "min(items)"))

    result = check(project, run_tests=False)

    assert result.included == ["first"]
    assert result.combined["second"].conflicts == ("app.py",)
    assert git(project, "status", "--porcelain") == ""


def test_bring_in_puts_the_result_in_the_main_folder_and_keeps_its_own_work(project):
    write(copy_of(project, "tax"), "tax.py", "RATE = 0.1\n")
    write(project, "notes.txt", "my own work\n")

    result = bring_in(project, ["tax"])

    assert result.brought == ["tax.py"]
    assert (project / "tax.py").read_text(encoding="utf-8") == "RATE = 0.1\n"
    assert (project / "notes.txt").read_text(encoding="utf-8") == "my own work\n"
    assert git(project, "log", "--oneline").count("\n") == 0  # Nothing committed.


def test_bring_in_refuses_a_file_the_main_folder_has_changed(project):
    write(copy_of(project, "copy"), "app.py", APP + "\nX = 1\n")
    write(project, "app.py", APP + "\nMINE = 2\n")

    with pytest.raises(WorktreeError, match="uncommitted changes in app.py"):
        bring_in(project, ["copy"])

    assert (project / "app.py").read_text(encoding="utf-8") == APP + "\nMINE = 2\n"


def test_undo_takes_back_what_was_brought_in(project):
    write(copy_of(project, "tax"), "tax.py", "RATE = 0.1\n")
    bring_in(project, ["tax"])

    CheckpointStore(project).undo()

    assert not (project / "tax.py").exists()


def test_a_deleted_file_is_brought_in_as_a_deletion_and_undone(project):
    copy = copy_of(project, "cleanup")
    (copy / "app.py").unlink()
    write(copy, "tests/test_app.py", "")

    bring_in(project, ["cleanup"])

    assert not (project / "app.py").exists()
    CheckpointStore(project).undo()
    assert (project / "app.py").read_text(encoding="utf-8") == APP


def test_a_repository_with_hooks_and_a_hostile_config_runs_nothing(project, tmp_path):
    marker = tmp_path / "ran"
    hooks = project / ".git" / "hooks"
    hooks.mkdir(exist_ok=True)
    hook = hooks / "post-checkout"
    hook.write_text(f"#!/bin/sh\ntouch '{marker}'\n", encoding="utf-8")
    hook.chmod(0o755)
    for hook_name in ("pre-merge-commit", "post-merge", "pre-commit"):
        script = hooks / hook_name
        script.write_text(f"#!/bin/sh\ntouch '{marker}'\n", encoding="utf-8")
        script.chmod(0o755)
    git(project, "config", "core.fsmonitor", f"touch '{marker}'")
    git(project, "config", "diff.external", f"touch '{marker}'")
    git(project, "config", "core.pager", f"touch '{marker}'")
    write(copy_of(project, "safe"), "tax.py", "RATE = 0.1\n")

    result = check(project, run_tests=False)
    bring_in(project, ["safe"])

    assert result.included == ["safe"]
    assert not marker.exists()


def test_a_folder_that_is_not_a_repository_is_a_plain_error(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    with pytest.raises(WorktreeError, match="not inside a Git repository"):
        check(tmp_path)


def test_a_copy_with_unsaved_work_is_not_removed(project):
    copy = copy_of(project, "unsaved")
    write(copy, "tax.py", "RATE = 0.1\n")

    with pytest.raises(WorktreeError, match="is not in the main folder yet"):
        remove_brought(project, ["unsaved"], lambda name: True)

    assert (copy / "tax.py").exists()


def test_a_copy_whose_files_are_in_the_main_folder_is_removed(project):
    copy = copy_of(project, "done")
    write(copy, "tax.py", "RATE = 0.1\n")
    bring_in(project, ["done"])

    removed = remove_brought(project, ["done"], lambda name: True)

    assert removed == ["done"]
    assert not copy.exists()
    assert (project / "tax.py").exists()


def test_the_command_shows_each_copy_and_brings_in_only_on_request(project, monkeypatch):
    from typer.testing import CliRunner

    from anka.cli.main import app

    monkeypatch.chdir(project)
    write(copy_of(project, "tax"), "tax.py", "RATE = 0.1\n")
    runner = CliRunner()

    shown = runner.invoke(app, ["worktree", "together"])
    assert shown.exit_code == 0, shown.output
    assert "tax: tax.py. goes in cleanly" in shown.output
    assert not (project / "tax.py").exists()

    brought = runner.invoke(app, ["worktree", "together", "tax", "--bring-in"])
    assert brought.exit_code == 0, brought.output
    assert "Brought in 1 files" in brought.output
    assert (project / "tax.py").exists()


def test_the_desktop_lists_and_brings_in_copies_through_its_one_method(project):
    from anka.desktop.api import Api

    write(copy_of(project, "tax"), "tax.py", "RATE = 0.1\n")
    api = Api(folder=project)
    try:
        listed = api.call("together", {"root": str(project), "names": ["tax"]})
        assert listed["ok"] and listed["included"] == ["tax"]
        assert not (project / "tax.py").exists()
        brought = api.call("bring_in", {"root": str(project), "names": ["tax"]})
        assert brought["ok"] and brought["files"] == ["tax.py"]
        assert (project / "tax.py").exists()
        refused = api.call("together", {"root": str(project.parent), "names": []})
        assert refused["ok"] is False
        bad = api.call("bring_in", {"root": str(project), "names": ["../x"]})
        assert bad["ok"] is False
    finally:
        api._shutdown()
