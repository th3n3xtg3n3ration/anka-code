# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""An edit that a rule asks about waits for a yes to that exact edit, as a command does."""

import asyncio
import subprocess
from io import StringIO
from types import SimpleNamespace

import pytest
from rich.console import Console

from anka.agent import examples
from anka.agent.policy import USER, Policy, parse_rule
from anka.execution import worker as worker_module
from anka.execution.autonomous import AutonomousExecutor
from anka.execution.parking import PREVIEW, edit_action, fingerprint
from anka.execution.worker import TaskWorker
from anka.kernel.store import CANCELLED, FAILED, SUCCEEDED, WAITING, TaskStore
from tests.scripted import ScriptedGateway
from tests.unit.test_unattended import FIX, FIXED, OLD, PASSED, ScriptedValidator, edit

MUL = edit("return 0", "return a * b")
NOTES = edit("notes", "notes changed", path="notes.txt")


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(worker_module, "HEARTBEAT_SECONDS", 0.02)

    async def nothing(*_args):
        return examples.Report()

    monkeypatch.setattr(examples, "check", nothing)


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    root = tmp_path / "project"
    root.mkdir()
    (root / "calc.py").write_text(OLD, encoding="utf-8")
    (root / "notes.txt").write_text("notes\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return SimpleNamespace(
        root=root, store=TaskStore(tmp_path / "state" / "tasks.db"), out=StringIO()
    )


def worker_for(world, gateway, validator, rules=("edit:calc.py",), park=True):
    def factory():
        executor = AutonomousExecutor(
            root_path=world.root,
            console=Console(file=world.out, color_system=None, width=120),
            gateway=gateway,
            validator=validator,
        )
        executor.policy = Policy([parse_rule(text, "ask", USER) for text in rules])
        return executor

    return TaskWorker(world.store, world.root, factory, park=park)


def run(worker):
    asyncio.run(worker.run())


def text_of(project, name):
    return (project / name).read_text(encoding="utf-8")


def test_an_edit_that_needs_a_yes_waits_and_the_project_is_untouched(world):
    task = world.store.submit(world.root, "fix the add function")
    gateway = ScriptedGateway(FIX)
    run(worker_for(world, gateway, ScriptedValidator(PASSED)))
    record = world.store.get(task.id)
    assert record.status == WAITING
    assert record.question["kind"] == "edit" and record.question["path"] == "calc.py"
    assert "a + b" in record.question["preview"]
    assert len(gateway.requests) == 1  # The model was not asked again after the park.
    assert text_of(world.root, "calc.py") == OLD


def test_a_yes_lets_the_edit_through_when_the_model_makes_it_again(world):
    task = world.store.submit(world.root, "fix the add function")
    gateway = ScriptedGateway(FIX, FIX, "Done.")
    validator = ScriptedValidator(PASSED, PASSED)
    run(worker_for(world, gateway, validator))
    world.store.answer(task.id, True)
    run(worker_for(world, gateway, validator))
    assert world.store.get(task.id).status == SUCCEEDED
    assert text_of(world.root, "calc.py") == FIXED
    assert "do again what waited for a yes (calc.py)" in str(gateway.requests[1])


def test_a_no_cancels_and_writes_nothing(world):
    task = world.store.submit(world.root, "fix the add function")
    run(worker_for(world, ScriptedGateway(FIX), ScriptedValidator()))
    assert world.store.answer(task.id, False).status == CANCELLED
    assert text_of(world.root, "calc.py") == OLD


def test_the_yes_is_for_that_very_edit(world):
    task = world.store.submit(world.root, "fix the add function")
    run(worker_for(world, ScriptedGateway(FIX), ScriptedValidator()))
    world.store.answer(task.id, True)
    run(worker_for(world, ScriptedGateway(MUL, "Done."), ScriptedValidator()))
    record = world.store.get(task.id)
    assert record.status == WAITING
    assert "a * b" in record.question["preview"]
    assert text_of(world.root, "calc.py") == OLD


def test_each_edit_asks_once_and_a_yes_is_kept_with_the_copy(world):
    rules = ("edit:calc.py", "edit:notes.txt")
    task = world.store.submit(world.root, "change two files")
    validator = ScriptedValidator(*[PASSED] * 5)
    run(worker_for(world, ScriptedGateway(FIX), validator, rules))
    world.store.answer(task.id, True)
    run(worker_for(world, ScriptedGateway(FIX, NOTES), validator, rules))
    assert world.store.get(task.id).question["path"] == "notes.txt"
    world.store.answer(task.id, True)
    gateway = ScriptedGateway(NOTES, "Done.")
    run(worker_for(world, gateway, validator, rules))
    assert world.store.get(task.id).status == SUCCEEDED
    assert text_of(world.root, "calc.py") == FIXED
    assert text_of(world.root, "notes.txt") == "notes changed\n"


def test_without_parking_the_edit_is_refused_and_nothing_is_written(world):
    task = world.store.submit(world.root, "fix the add function")
    run(worker_for(world, ScriptedGateway(FIX, "Done."), ScriptedValidator(), park=False))
    record = world.store.get(task.id)
    assert record.status == FAILED and record.question is None
    assert text_of(world.root, "calc.py") == OLD


def test_the_fingerprint_is_for_one_file_one_content_and_one_before():
    first = edit_action("calc.py", b"old", b"new")
    assert fingerprint(first) == fingerprint(edit_action("calc.py", b"old", b"new"))
    assert fingerprint(first) != fingerprint(edit_action("calc.py", b"old", b"newer"))
    assert fingerprint(first) != fingerprint(edit_action("calc.py", b"older", b"new"))
    assert fingerprint(first) != fingerprint(edit_action("other.py", b"old", b"new"))
    assert fingerprint(first) != fingerprint(edit_action("calc.py", b"old", None))


def test_a_deletion_and_a_long_or_odd_content_are_shown_safely():
    removed = edit_action("calc.py", b"old", None)
    assert removed["preview"] == "" and removed["path"] == "calc.py"
    long = edit_action("calc.py", b"", "é".encode("utf-8") * PREVIEW)
    assert len(long["preview"]) <= PREVIEW
    broken = edit_action("calc.py", b"", b"\xff\xfe bad bytes")
    assert "bad bytes" in broken["preview"]


def test_a_yes_is_written_with_the_copy_as_soon_as_it_is_given(world, tmp_path):
    from anka.execution import kept

    executor = AutonomousExecutor(root_path=world.root, gateway=ScriptedGateway())
    executor.keep_copy, executor.task_id = True, "task-yes"
    executor._copy_in_use = SimpleNamespace(base={})
    executor.grant = lambda refusal: True
    refusal = edit_action("calc.py", b"old", b"new")
    assert executor._granted(refusal) is True
    assert kept.load(kept.folder_for("task-yes"))["approved"] == [fingerprint(refusal)]
