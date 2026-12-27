# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/parts end to end: two parts in their own copies, a yes, and nothing brought in without tests."""

import contextlib
import json
import os
import subprocess
from io import StringIO
from types import SimpleNamespace

import pytest
from rich.console import Console

from anka.agent import parts as plans
from anka.cli import parts_console
from anka.cli import worktree as worktrees
from anka.execution.checkpoint import CheckpointStore
from tests.scripted import ScriptedGateway, call

GIT = {
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@localhost",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@localhost",
}


def git(folder, *args):
    subprocess.run(
        ["git", *args], cwd=folder, check=True, capture_output=True, env={**os.environ, **GIT}
    )


def item(title, file):
    return {"title": title, "task": f"Write {file}.", "files": [file], "needs": []}


class Shell(SimpleNamespace):
    """What the console uses of the shell, and nothing else."""

    def _model_name(self):
        return "scripted"

    def _count(self, _tokens, _cost):
        pass

    def _beside(self, _text):
        return contextlib.nullcontext()

    async def _confirmed(self, _shown, no=""):
        return True


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    root = tmp_path / "project"
    root.mkdir()
    (root / "README.md").write_text("hello\n", encoding="utf-8")
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "start")
    return root


def shell_for(root, *replies):
    gateway = ScriptedGateway(*replies)
    console = Console(file=StringIO(), width=120, color_system=None)
    return Shell(
        root_path=root, gateway=gateway, console=console, state=SimpleNamespace(mode="ask")
    ), console


def text_of(request):
    return request.prompt + "\n".join(message.content for message in request.messages)


def part_named(request):
    """The part whose request this is, or '' for the planner's."""
    for name in ("one", "two"):
        if f"Your part: {name}." in text_of(request):
            return name
    return ""


async def test_two_parts_side_by_side_each_in_its_copy_and_nothing_in_the_project(project):
    plan = json.dumps({"parts": [item("one", "one.txt"), item("two", "two.txt")]})
    seen = {}

    def answer(request):
        # Each part writes its file once, then says it is done.
        name = part_named(request)
        count = seen.get(name, 0)
        seen[name] = count + 1
        if not name:
            return "Done."
        if count == 0:
            return call("write_file", path=f"{name}.txt", content=name)
        return f"{name} done."

    shell, console = shell_for(project, plan, answer, answer, answer, answer)
    await parts_console.command(shell, "make two files")
    text = console.file.getvalue()
    assert "1. one: done" in text and "2. two: done" in text, text
    # Nothing was tested, so nothing is offered to the project.
    assert "The tests did not run" in text
    assert "one.txt" in text and "two.txt" in text  # Each copy's change is shown.
    assert not (project / "one.txt").exists() and not (project / "two.txt").exists()
    saved = plans.load(project)
    assert [part.state for part in saved.parts] == [plans.DONE, plans.DONE]
    assert all(part.worktree and part.session for part in saved.parts)


async def test_a_passing_result_is_brought_in_after_a_yes_and_undo_can_take_it_back(project):
    (project / "tests").mkdir()
    (project / "tests" / "test_ok.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "tests")
    plan = json.dumps({"parts": [item("one", "one.txt"), item("two", "two.txt")]})
    seen = {}

    def answer(request):
        name = part_named(request)
        seen[name] = seen.get(name, 0) + 1
        if not name:
            return "Done."
        if seen[name] == 1:
            return call("write_file", path=f"{name}.txt", content=name)
        return f"{name} done."

    shell, console = shell_for(project, plan, answer, answer, answer, answer)
    await parts_console.command(shell, "make two files")
    text = console.file.getvalue()
    assert "The tests pass with all of them together" in text, text
    assert (project / "one.txt").read_text(encoding="utf-8").strip() == "one"
    assert (project / "two.txt").read_text(encoding="utf-8").strip() == "two"
    assert "Brought in 2 files" in text
    assert plans.load(project).brought
    # The bring-in is one checkpoint: undoing it takes both files back.
    store = CheckpointStore(project)
    store.undo(store.last_change()["id"])
    assert not (project / "one.txt").exists() and not (project / "two.txt").exists()


async def test_one_part_is_said_so_and_nothing_starts(project):
    plan = json.dumps({"parts": [item("only", "x.txt")]})
    shell, console = shell_for(project, plan)
    await parts_console.command(shell, "small thing")
    assert "One part is enough" in console.file.getvalue()
    assert plans.load(project) is None


async def test_again_without_a_plan_says_so(project):
    shell, _console = shell_for(project)
    with pytest.raises(RuntimeError):
        await parts_console.command(shell, "again")
    assert plans.load(project) is None


async def test_a_failed_part_keeps_its_copy_and_again_does_only_that_part(project):
    plan = json.dumps({"parts": [item("one", "one.txt"), item("two", "two.txt")]})
    seen = {}

    def answer(request):
        name = part_named(request)
        seen[name] = seen.get(name, 0) + 1
        if not name:
            return "Done."
        if name == "two" and seen[name] == 1:
            raise RuntimeError("the model is gone")
        return f"{name} done."

    shell, console = shell_for(project, plan, answer, answer, answer, answer)
    await parts_console.command(shell, "two things")
    text = console.file.getvalue()
    assert "2. two: failed. the model is gone" in text, text
    assert "The copies of the failed parts stay" in text
    saved = plans.load(project)
    assert saved.part(1).state == plans.DONE and saved.part(2).state == plans.FAILED
    assert saved.part(2).worktree in [name for name, *_ in worktrees.listing(project)]

    shell.console = Console(file=StringIO(), width=120, color_system=None)
    await parts_console.command(shell, "again")
    again = plans.load(project)
    assert [part.state for part in again.parts] == [plans.DONE, plans.DONE]
    # Part one was not started again; part two was, and its copy was used again.
    assert seen["one"] == 1 and seen["two"] == 2


async def test_parts_naming_the_same_file_run_one_after_the_other(project):
    plan = json.dumps({"parts": [item("one", "shared.txt"), item("two", "shared.txt")]})
    shell, _console = shell_for(project, plan)
    await parts_console.command(shell, "one file twice")
    saved = plans.load(project)
    assert saved.part(2).needs == (1,)
