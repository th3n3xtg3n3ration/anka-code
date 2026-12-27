# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A waiting task keeps its copy: pause, park and resume go on in the same copy."""

import asyncio
import os
import subprocess
from io import StringIO
from types import SimpleNamespace

import pytest
from rich.console import Console

from anka.agent import examples
from anka.execution import followup, kept
from anka.execution import worker as worker_module
from anka.execution.autonomous import AutonomousExecutor
from anka.execution.parking import GRANT_SECONDS, ParkRequested, action, fingerprint
from anka.execution.worker import TaskWorker
from anka.execution.workspace_copy import WorkspaceCopy
from anka.kernel.store import CANCELLED, FAILED, PAUSED, QUEUED, SUCCEEDED, WAITING, TaskStore
from anka.workspace import remove_tree
from tests.scripted import ScriptedGateway
from tests.unit.test_unattended import FIX, FIXED, OLD, PASSED, ScriptedValidator

NETWORK = action("command", "pip install requests", "")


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
        root=root,
        store=TaskStore(tmp_path / "state" / "tasks.db"),
        out=StringIO(),
        kept=tmp_path / "config" / "kept",
    )


def worker_for(world, gateway, validator, park=True):
    def factory():
        console = Console(file=world.out, color_system=None, width=120)
        return AutonomousExecutor(
            root_path=world.root, console=console, gateway=gateway, validator=validator
        )

    return TaskWorker(world.store, world.root, factory, park=park)


def run(worker):
    asyncio.run(worker.run())


class PausingValidator(ScriptedValidator):
    """The first check asks the worker to pause and then waits; later checks pass."""

    def __init__(self, store, task_id):
        super().__init__(*[PASSED] * 10)
        self.store, self.task_id, self.calls = store, task_id, 0

    async def validate_async(self, changes, **options):
        self.calls += 1
        if self.calls == 1:
            self.store.pause(self.task_id)
            await asyncio.sleep(60)
        return await super().validate_async(changes, **options)


class ParkingValidator(ScriptedValidator):
    """Stands in for the check of an action that needs a yes: the real grant decides."""

    def __init__(self, store, task_id, refusal):
        super().__init__(PASSED, PASSED, PASSED)
        self.store, self.task_id, self.refusal = store, task_id, refusal

    async def validate_async(self, changes, **options):
        if not self.store.use_grant(self.task_id, fingerprint(self.refusal)):
            raise ParkRequested(self.refusal)
        return await super().validate_async(changes, **options)


def write_user(world, name, text):
    (world.root / name).write_text(text, encoding="utf-8")


def paused_task(world, after_pause):
    """A task paused while its change is in the copy and not yet checked; ``after_pause`` are the
    model's replies once it runs again. The first run's replies: the change, then its end."""
    task = world.store.submit(world.root, "fix the add function")
    validator = PausingValidator(world.store, task.id)
    gateway = ScriptedGateway(FIX, "Done.", *after_pause)
    run(worker_for(world, gateway, validator))
    assert world.store.get(task.id).status == PAUSED
    world.store.resume(task.id)
    return task, validator, gateway


def record_of(world, task_id):
    return kept.load(world.kept / task_id)


# Pause and resume ---------------------------------------------------------


def test_a_paused_task_keeps_its_copy_and_resumes_in_it(world):
    task = world.store.submit(world.root, "fix the add function")
    gateway = ScriptedGateway(FIX, "Done.", "Done.")
    validator = PausingValidator(world.store, task.id)
    run(worker_for(world, gateway, validator))
    assert world.store.get(task.id).status == PAUSED
    assert (world.kept / task.id / kept.WORK).is_dir()
    assert record_of(world, task.id)["base"]["calc.py"]
    assert (world.root / "calc.py").read_text(encoding="utf-8") == OLD

    world.store.resume(task.id)
    run(worker_for(world, gateway, validator))
    # The model did not write its change again: the copy still had it.
    assert len(gateway.requests) == 3
    assert world.store.get(task.id).status == SUCCEEDED
    assert (world.root / "calc.py").read_text(encoding="utf-8") == FIXED
    assert not (world.kept / task.id).exists()  # The copy goes when the task ends.


def test_the_resumed_run_is_told_what_is_done_and_what_is_next(world):
    task = world.store.submit(world.root, "fix the add function")
    gateway = ScriptedGateway(FIX, "Done.", "Done.")
    validator = PausingValidator(world.store, task.id)
    run(worker_for(world, gateway, validator))
    world.store.resume(task.id)
    run(worker_for(world, gateway, validator))
    told = str(gateway.requests[-1])
    assert "This task waited" in told and "Done and checked again: nothing yet" in told
    assert "Next: finish the task" in told


def test_a_user_change_to_another_file_is_taken_up(world):
    task, validator, gateway = paused_task(world, ["Done."])
    write_user(world, "notes.txt", "written by a person\n")
    run(worker_for(world, gateway, validator))
    assert world.store.get(task.id).status == SUCCEEDED
    assert "Taken up from the project: notes.txt" in world.out.getvalue()
    assert (world.root / "notes.txt").read_text(encoding="utf-8") == "written by a person\n"
    assert (world.root / "calc.py").read_text(encoding="utf-8") == FIXED


def test_a_file_both_the_user_and_the_task_changed_waits_and_nothing_is_overwritten(world):
    task, validator, gateway = paused_task(world, ["Done."])
    write_user(world, "calc.py", "edited by a person\n")
    run(worker_for(world, gateway, validator))
    record = world.store.get(task.id)
    assert record.status == WAITING
    assert record.question["kind"] == "conflict" and record.question["files"] == ["calc.py"]
    assert (world.root / "calc.py").read_text(encoding="utf-8") == "edited by a person\n"
    assert (world.kept / task.id).exists()  # Its copy stays until the user answers.


@pytest.mark.parametrize("damage", ["gone", "garbage"])
def test_a_copy_or_record_that_is_gone_or_damaged_starts_again_in_one_line(world, damage):
    task, validator, gateway = paused_task(world, [FIX, "Done."])
    if damage == "gone":
        remove_tree(world.kept / task.id / kept.WORK)
    else:
        (world.kept / task.id / kept.RECORD).write_text("{not json", encoding="utf-8")
    run(worker_for(world, gateway, validator))
    assert world.store.get(task.id).status == SUCCEEDED
    assert world.out.getvalue().count("gone or damaged") == 1
    assert (world.root / "calc.py").read_text(encoding="utf-8") == FIXED


def test_a_waiting_task_keeps_its_copy_when_another_worker_starts(world):
    task = world.store.submit(world.root, "fix the add function")
    validator = ParkingValidator(world.store, task.id, NETWORK)
    run(worker_for(world, ScriptedGateway(FIX, "Done."), validator))
    assert world.store.get(task.id).status == WAITING
    run(worker_for(world, ScriptedGateway(), ScriptedValidator()))  # Another start, empty queue.
    assert (world.kept / task.id / kept.WORK).is_dir()


# A parked approval --------------------------------------------------------


def test_a_parked_approval_resumes_in_the_kept_copy_after_the_yes(world):
    task = world.store.submit(world.root, "fix the add function")
    gateway = ScriptedGateway(FIX, "Done.", "Done.")
    validator = ParkingValidator(world.store, task.id, NETWORK)
    run(worker_for(world, gateway, validator))
    assert world.store.get(task.id).status == WAITING
    assert (world.kept / task.id / kept.WORK).is_dir()

    world.store.answer(task.id, True)
    run(worker_for(world, gateway, validator))
    assert world.store.get(task.id).status == SUCCEEDED
    assert (world.root / "calc.py").read_text(encoding="utf-8") == FIXED
    assert not (world.kept / task.id).exists()


def test_a_no_cancels_and_the_copy_goes_at_the_next_start(world):
    task = world.store.submit(world.root, "fix the add function")
    run(
        worker_for(
            world, ScriptedGateway(FIX, "Done."), ParkingValidator(world.store, task.id, NETWORK)
        )
    )
    assert world.store.answer(task.id, False).status == CANCELLED
    assert (world.kept / task.id).is_dir()  # Not while it waits, and not before the sweep either.
    kept.sweep(world.store)
    assert not (world.kept / task.id).exists()


def test_cancelling_a_waiting_task_is_possible_and_removes_its_copy_at_the_next_start(world):
    task = world.store.submit(world.root, "fix the add function")
    run(
        worker_for(
            world, ScriptedGateway(FIX, "Done."), ParkingValidator(world.store, task.id, NETWORK)
        )
    )
    assert (world.kept / task.id).is_dir()
    assert world.store.cancel(task.id).status == CANCELLED
    assert world.store.get(task.id).question is None
    kept.sweep(world.store)
    assert not (world.kept / task.id).exists()


# The record ---------------------------------------------------------------


def killed(*_args):
    raise KeyboardInterrupt  # Stands for the process being killed at that moment.


@pytest.mark.parametrize("point", ["fsync", "replace"])
def test_a_stop_during_the_record_write_leaves_the_old_record_whole(world, point):
    folder = world.kept / "task-one"
    kept.save(folder, "fix", {"calc.py": "a" * 64}, [kept.step("first", ["calc.py"], "", True)])
    old = kept.load(folder)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, point, killed)
        with pytest.raises(KeyboardInterrupt):
            kept.save(folder, "fix", {"calc.py": "b" * 64}, [])
    assert kept.load(folder) == old
    assert [item.name for item in folder.iterdir()] == [kept.RECORD]


def test_a_stop_during_the_first_record_leaves_no_record_and_starts_again(world):
    folder = world.kept / "task-two"
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "replace", killed)
        with pytest.raises(KeyboardInterrupt):
            kept.save(folder, "fix", {}, [])
    assert kept.load(folder) is None


def test_a_record_of_another_version_or_with_bad_steps_is_not_trusted(tmp_path):
    folder = tmp_path / "x"
    folder.mkdir()
    for text in (
        '{"version": 2, "base": {}, "steps": []}',
        '{"version": 1, "base": {"a": 1}, "steps": []}',
        '{"version": 1, "base": {}, "steps": [{"text": "x"}]}',
        "[]",
    ):
        (folder / kept.RECORD).write_text(text, encoding="utf-8")
        assert kept.load(folder) is None


def test_a_task_name_that_could_leave_the_folder_is_refused(world):
    for name in ("../x", "a/b", "..", ""):
        with pytest.raises(ValueError):
            kept.folder_for(name)


def test_only_the_last_steps_are_kept(world):
    steps = [kept.step(str(n), [], "", True) for n in range(kept.MAX_STEPS + 5)]
    kept.save(world.kept / "t", "x", {}, steps)
    assert [item["text"] for item in kept.load(world.kept / "t")["steps"]][0] == "5"


# Leftovers ----------------------------------------------------------------


def test_leftovers_of_tasks_that_ended_or_no_longer_exist_are_removed_at_the_start(world):
    queued = world.store.submit(world.root, "later")
    done = world.store.submit(world.root, "done")
    world.store.cancel(done.id)
    for name in (queued.id, done.id, "task-gone"):
        kept.save(world.kept / name, "x", {}, [])
    kept.sweep(world.store)
    assert (world.kept / queued.id).is_dir()
    assert not (world.kept / done.id).exists()
    assert not (world.kept / "task-gone").exists()


def test_two_workers_run_a_waiting_task_once_and_neither_removes_its_copy(world):
    task = world.store.submit(world.root, "fix the add function")
    run(
        worker_for(
            world, ScriptedGateway(FIX, "Done."), ParkingValidator(world.store, task.id, NETWORK)
        )
    )
    world.store.answer(task.id, True)
    gateway, validator = ScriptedGateway("Done."), ParkingValidator(world.store, task.id, NETWORK)
    started = []

    def factory():
        started.append(1)
        console = Console(file=world.out, color_system=None, width=120)
        return AutonomousExecutor(
            root_path=world.root, console=console, gateway=gateway, validator=validator
        )

    first = TaskWorker(world.store, world.root, factory, park=True)
    second = TaskWorker(world.store, world.root, factory, park=True)

    async def both():
        await asyncio.gather(first.run(), second.run())

    asyncio.run(both())
    assert started == [1]  # Only one worker takes the task.
    assert world.store.get(task.id).status == SUCCEEDED


# The copy itself ----------------------------------------------------------


def test_a_reopened_copy_knows_what_the_project_looked_like_when_it_started(world, tmp_path):
    copy = WorkspaceCopy(world.root, tmp_path / "scratch")
    reopened = WorkspaceCopy.reopen(world.root, tmp_path / "scratch", copy.base)
    assert reopened.root == copy.root and reopened.base == copy.base
    with pytest.raises(RuntimeError):
        WorkspaceCopy.reopen(world.root, tmp_path / "missing", copy.base)


def test_resume_text_is_short_and_treats_the_steps_as_data():
    text = kept.resume_request("Fix it", ["wrote add"], ["tests failed"], "finish the task")
    assert text.startswith("Fix it")
    assert "Done and checked again: wrote add." in text
    assert "Not proven, so do it again: tests failed." in text
    assert "[This task waited" in text


def test_the_queued_status_is_not_touched_by_the_sweep(world):
    task = world.store.submit(world.root, "later")
    assert world.store.get(task.id).status == QUEUED
    kept.save(world.kept / task.id, "later", {}, [])
    kept.sweep(world.store)
    assert (world.kept / task.id).is_dir()


def test_the_grant_lapses_after_a_day_as_before():
    assert GRANT_SECONDS == 24 * 60 * 60


@pytest.mark.skipif(os.name == "nt", reason="Windows has no such modes")
def test_the_kept_folder_is_private_to_the_user(world):
    import stat

    folder = world.kept / "task-mode"
    kept.save(folder, "x", {}, [])
    for place in (world.kept, folder):
        assert stat.S_IMODE(place.stat().st_mode) == 0o700


def test_a_file_the_user_added_meanwhile_is_taken_up(world, tmp_path):
    copy = WorkspaceCopy(world.root, tmp_path / "scratch")
    write_user(world, "new.txt", "added\n")
    taken, _joined, conflicts = copy.take_up()
    assert "new.txt" in taken and conflicts == []
    assert (copy.root / "new.txt").read_text(encoding="utf-8") == "added\n"


def test_a_secret_the_user_added_is_not_taken_up(world, tmp_path):
    # Git's ignore rules decide, the same as for the first copy.
    copy = WorkspaceCopy(world.root, tmp_path / "scratch")
    write_user(world, ".gitignore", ".env\n")
    write_user(world, ".env", "TOKEN=1\n")
    copy = WorkspaceCopy(world.root, tmp_path / "scratch2")
    taken, _joined, _conflicts = copy.take_up()
    assert ".env" not in taken and not (copy.root / ".env").exists()


def test_a_new_file_of_the_same_name_made_by_both_is_a_conflict(world, tmp_path):
    copy = WorkspaceCopy(world.root, tmp_path / "scratch")
    write_user(world, "new.txt", "the user\n")
    (copy.root / "new.txt").write_text("the task\n", encoding="utf-8")
    taken, _joined, conflicts = copy.take_up()
    assert conflicts == ["new.txt"] and "new.txt" not in taken
    assert (world.root / "new.txt").read_text(encoding="utf-8") == "the user\n"


def test_a_resumed_task_that_fails_keeps_its_changes_as_the_last_task(world):
    from anka.execution import followup
    from anka.execution.validation import ValidationStatus

    task, validator, gateway = paused_task(world, ["Done."] * 10)
    validator.statuses = [ValidationStatus.FAILED] * 10
    run(worker_for(world, gateway, validator))
    assert world.store.get(task.id).status == FAILED
    kept_last = followup.recall(world.root)
    assert [change.path for change in kept_last.changes] == ["calc.py"]
    assert kept_last.changes[0].after == FIXED.encode("utf-8")
    assert not (world.kept / task.id).exists()
    assert (world.root / "calc.py").read_text(encoding="utf-8") == OLD


def test_a_cancelled_task_keeps_its_changes_as_the_last_task(world):
    from anka.execution import followup

    task = world.store.submit(world.root, "fix the add function")

    class CancelingValidator(ScriptedValidator):
        async def validate_async(self, changes, **options):
            world.store.cancel(task.id)
            await asyncio.sleep(60)

    run(worker_for(world, ScriptedGateway(FIX, "Done."), CancelingValidator()))
    assert world.store.get(task.id).status == CANCELLED
    assert [change.path for change in followup.recall(world.root).changes] == ["calc.py"]
    assert not (world.kept / task.id).exists()


def test_a_file_both_changed_in_other_lines_is_joined(world, tmp_path):
    (world.root / "notes.txt").write_text("a\nb\nc\n", encoding="utf-8")
    copy = WorkspaceCopy(world.root, tmp_path / "scratch")
    (copy.root / "notes.txt").write_text("A\nb\nc\n", encoding="utf-8")
    write_user(world, "notes.txt", "a\nb\nC\n")
    taken, joined, conflicts = copy.take_up()
    assert joined == ["notes.txt"] and conflicts == [] and taken == []
    assert (copy.root / "notes.txt").read_text(encoding="utf-8") == "A\nb\nC\n"
    assert (world.root / "notes.txt").read_text(encoding="utf-8") == "a\nb\nC\n"
    changes = copy.changes()
    assert [(c.path, c.before, c.after) for c in changes] == [
        ("notes.txt", b"a\nb\nC\n", b"A\nb\nC\n")
    ]


def test_a_file_both_changed_in_the_same_line_is_a_conflict(world, tmp_path):
    (world.root / "notes.txt").write_text("a\nb\nc\n", encoding="utf-8")
    copy = WorkspaceCopy(world.root, tmp_path / "scratch")
    (copy.root / "notes.txt").write_text("a\nTASK\nc\n", encoding="utf-8")
    write_user(world, "notes.txt", "a\nUSER\nc\n")
    taken, joined, conflicts = copy.take_up()
    assert conflicts == ["notes.txt"] and joined == []
    assert (copy.root / "notes.txt").read_text(encoding="utf-8") == "a\nTASK\nc\n"
    assert (world.root / "notes.txt").read_text(encoding="utf-8") == "a\nUSER\nc\n"


def test_a_real_conflict_waits_for_the_user_and_nothing_is_overwritten(world):
    task, validator, gateway = paused_task(world, ["Done."])
    write_user(world, "calc.py", "def add(a, b):\n    return 0  # by a person\n")
    run(worker_for(world, gateway, validator))
    record = world.store.get(task.id)
    assert record.status == WAITING
    assert record.question["kind"] == "conflict" and record.question["files"] == ["calc.py"]
    assert "calc.py" in record.question["text"]
    assert (world.root / "calc.py").read_text(encoding="utf-8").endswith("by a person\n")
    # The task's own version is already readable as the project's last task.
    assert [c.path for c in followup.recall(world.root).changes] == ["calc.py"]


def test_a_yes_takes_the_users_version_and_the_task_redoes_its_part(world):
    task, validator, gateway = paused_task(world, ["Done."])
    write_user(world, "calc.py", "def add(a, b):\n    return 0  # by a person\n")
    run(worker_for(world, gateway, validator))
    world.store.answer(task.id, True)
    gateway = ScriptedGateway(FIX, "Done.")
    run(worker_for(world, gateway, validator))
    assert world.store.get(task.id).status == SUCCEEDED
    assert (world.root / "calc.py").read_text(encoding="utf-8") == (
        "def add(a, b):\n    return a + b  # by a person\n"
    )


def test_a_no_stops_the_task_and_its_changes_stay_readable(world):
    task, validator, gateway = paused_task(world, ["Done."])
    write_user(world, "calc.py", "def add(a, b):\n    return 0  # by a person\n")
    run(worker_for(world, gateway, validator))
    world.store.answer(task.id, False)
    assert world.store.get(task.id).status == CANCELLED
    assert (world.root / "calc.py").read_text(encoding="utf-8").endswith("by a person\n")
    assert [c.path for c in followup.recall(world.root).changes] == ["calc.py"]
