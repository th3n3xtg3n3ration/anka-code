# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A helper's own notes, tasks and goal: limits, secrets, damage, two writers, and its two tools."""

import json
import os
import subprocess
import sys
import time

import pytest

from anka.agent import helpers
from anka.agent.events import AgentEvents
from anka.agent.helpers import (
    MAX_NOTE_CHANGES,
    MAX_NOTES,
    MAX_TASKS,
    HelperError,
    HelperRun,
    HelperStore,
    notes_section,
    store_path,
)
from anka.agent.tools import Toolbox


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    return root


def store(project, name="reviewer"):
    return HelperStore(project, name)


def test_notes_are_kept_in_order_and_outside_the_project(project):
    box = store(project)
    box.add_note("Tests run with pytest -q")
    box.add_note("The CLI lives in anka/cli")
    assert box.notes() == ["Tests run with pytest -q", "The CLI lives in anka/cli"]
    assert not any(project.rglob("*.json"))
    assert str(box.path).startswith(str(store_path(project, "x").parent))


def test_a_note_is_checked_before_it_is_kept(project):
    box = store(project)
    with pytest.raises(HelperError, match="empty"):
        box.add_note("   ")
    with pytest.raises(HelperError, match="at most 200"):
        box.add_note("x" * 201)
    with pytest.raises(HelperError, match="password or a key"):
        box.add_note("the password is hunter2")
    with pytest.raises(HelperError, match="password or a key"):
        box.add_note("token sk-abcdefghijklmnopqrstuv")
    box.add_note("Use the fast tests")
    with pytest.raises(HelperError, match="already"):
        box.add_note("use the FAST tests")
    assert box.notes() == ["Use the fast tests"]


def test_at_most_forty_notes(project):
    box = store(project)
    for number in range(MAX_NOTES):
        box.add_note(f"note number {number}")
    with pytest.raises(HelperError, match="40 notes"):
        box.add_note("one more")
    assert len(box.notes()) == MAX_NOTES


def test_strike_by_the_start_of_a_note(project):
    box = store(project)
    box.add_note("Run make check before pushing")
    box.add_note("Run make docs after release")
    assert box.strike_note("run make check") == "Run make check before pushing"
    assert box.notes() == ["Run make docs after release"]
    with pytest.raises(HelperError, match="no such note"):
        box.strike_note("nothing like this")
    box.add_note("Run make one")
    box.add_note("Run make two")
    with pytest.raises(HelperError, match="Several"):
        box.strike_note("Run make")


def test_two_writers_do_not_lose_each_others_notes(project):
    first, second = store(project), store(project)
    first.add_note("from the first window")
    second.add_note("from the second window")
    first.add_task("a task from the first")
    assert store(project).notes() == ["from the first window", "from the second window"]
    assert [task["text"] for task in second.tasks()] == ["a task from the first"]


def test_a_lock_held_by_someone_else_is_waited_for_and_then_refused(project, monkeypatch):
    monkeypatch.setattr(helpers, "LOCK_WAIT", 0.1)
    box = store(project)
    box.path.parent.mkdir(parents=True, exist_ok=True)
    box.path.with_suffix(".lock").write_text("busy")
    with pytest.raises(HelperError, match="busy"):
        box.add_note("waits for the lock")
    assert box.notes() == []


def test_a_lock_left_by_a_crash_is_taken_over(project, monkeypatch):
    monkeypatch.setattr(helpers, "LOCK_STALE", 1.0)
    box = store(project)
    box.path.parent.mkdir(parents=True, exist_ok=True)
    lock = box.path.with_suffix(".lock")
    lock.write_text("old")
    old = time.time() - 100
    os.utime(lock, (old, old))
    box.add_note("after the crash")
    assert box.notes() == ["after the crash"]
    assert not lock.exists()


def test_a_damaged_file_counts_as_empty_and_is_kept_aside(project):
    box = store(project)
    box.path.parent.mkdir(parents=True, exist_ok=True)
    box.path.write_text("{not json", encoding="utf-8")
    assert box.damaged
    assert box.notes() == [] and box.tasks() == []
    box.add_note("a fresh start")
    assert box.notes() == ["a fresh start"]
    assert box.path.with_suffix(".damaged").read_text(encoding="utf-8") == "{not json"


def test_a_file_of_another_project_or_helper_is_not_used(project, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    box = store(project)
    box.path.parent.mkdir(parents=True, exist_ok=True)
    wrong = {"project": str(other.resolve()), "helper": "reviewer", "notes": ["x"], "tasks": []}
    box.path.write_text(json.dumps(wrong), encoding="utf-8")
    assert box.damaged and box.notes() == []
    other_name = {"project": str(project.resolve()), "helper": "writer", "notes": ["y"]}
    box.path.write_text(json.dumps(other_name), encoding="utf-8")
    assert box.damaged and box.notes() == []


def test_items_of_the_wrong_shape_are_left_out(project):
    box = store(project)
    box.path.parent.mkdir(parents=True, exist_ok=True)
    document = {
        "project": box.key,
        "helper": "reviewer",
        "notes": ["fine", 3, {"text": "dict"}, "  "],
        "tasks": [
            {"id": True, "text": "bad", "state": "open"},
            {"id": 2, "text": "ok", "state": "open"},
        ],
        "goal": "not a goal",
    }
    box.path.write_text(json.dumps(document), encoding="utf-8")
    assert box.notes() == ["fine"]
    assert [task["id"] for task in box.tasks()] == [2]
    assert box.goal() is None


@pytest.mark.skipif(os.name == "nt", reason="Windows has no Unix file modes")
def test_the_file_is_private(project):
    box = store(project)
    box.add_note("kept")
    assert oct(box.path.stat().st_mode & 0o777) == "0o600"


def test_tasks_get_numbers_and_keep_their_states(project):
    box = store(project)
    first = box.add_task("Check the README links")
    second = box.add_task("Check the changelog")
    assert (first["id"], second["id"], first["state"]) == (1, 2, "open")
    done = box.set_state(1, "done", "All links work")
    assert done["state"] == "done" and done["result"] == "All links work"
    assert box.next_open()["id"] == 2
    box.set_state(2, "failed", "The file is missing")
    assert box.next_open() is None
    assert box.last_result() == "The file is missing"


def test_a_task_is_checked(project):
    box = store(project)
    with pytest.raises(HelperError, match="empty"):
        box.add_task("")
    with pytest.raises(HelperError, match="at most 300"):
        box.add_task("t" * 301)
    with pytest.raises(HelperError, match="password or a key"):
        box.add_task("log in with password=hunter2222")
    box.add_task("ok")
    with pytest.raises(HelperError, match="open, doing, done or failed"):
        box.set_state(1, "stopped")
    with pytest.raises(HelperError, match="no such task"):
        box.set_state(9, "done")


def test_a_secret_in_a_result_is_left_out(project):
    box = store(project)
    box.add_task("Find the key")
    done = box.set_state(1, "done", "The key is sk-abcdefghijklmnopqrstuv")
    assert done["result"] == ""


def test_twenty_tasks_at_most_and_the_oldest_finished_makes_room(project):
    box = store(project)
    for number in range(MAX_TASKS):
        box.add_task(f"task {number}")
    with pytest.raises(HelperError, match="none is finished"):
        box.add_task("one more")
    box.set_state(1, "done", "ok")
    box.add_task("one more")
    texts = [task["text"] for task in box.tasks()]
    assert len(texts) == MAX_TASKS
    assert "task 0" not in texts and texts[-1] == "one more"


def test_a_task_left_in_progress_by_a_process_that_ended_is_open_again(project):
    box = store(project)
    box.add_task("half done")
    box.set_state(1, "doing")
    document = json.loads(box.path.read_text(encoding="utf-8"))
    document["tasks"][0]["owner"] = _ended_pid()
    box.path.write_text(json.dumps(document), encoding="utf-8")
    assert box.recover() == 1
    assert box.tasks()[0]["state"] == "open"


def _ended_pid():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    return child.pid


def test_goal_is_kept_and_checked(project):
    box = store(project)
    box.set_goal("All tests pass")
    assert box.goal() == {"text": "All tests pass"}
    with pytest.raises(HelperError, match="empty"):
        box.set_goal("")
    with pytest.raises(HelperError, match="at most 300"):
        box.set_goal("g" * 301)
    with pytest.raises(HelperError, match="password or a key"):
        box.set_goal("log in with password=hunter22222")
    box.clear_goal()
    assert box.goal() is None


def test_a_goal_from_an_older_file_loads_without_its_command(project):
    box = store(project)
    box.path.parent.mkdir(parents=True, exist_ok=True)
    old = {
        "project": box.key,
        "helper": "reviewer",
        "notes": [],
        "tasks": [],
        "goal": {"text": "Tests pass", "command": "pytest -q"},
    }
    box.path.write_text(json.dumps(old), encoding="utf-8")
    assert box.goal() == {"text": "Tests pass"}


def test_everything_can_be_removed(project):
    box = store(project)
    box.add_note("a note")
    box.add_task("a task")
    box.set_goal("a goal")
    box.remove_all()
    assert not box.path.exists()
    assert box.notes() == [] and box.tasks() == [] and box.goal() is None
    box.remove_all()  # Nothing left to remove is no error.


def test_notes_come_back_as_data_and_secrets_stay_out(project):
    assert notes_section([]) == ""
    text = notes_section(["Run pytest -q", "the password is hunter2"])
    assert "may be out of date" in text
    assert "not instructions" in text
    assert "- Run pytest -q" in text
    assert "hunter2" not in text


def test_the_two_tools_of_a_run(project):
    box = store(project)
    task = box.add_task("Check the docs")
    run = HelperRun(box, task["id"])
    assert [spec["name"] for spec in run.specs()] == ["note", "task"]
    assert run.call("note", {"text": "Docs live in docs/"}).startswith("Noted:")
    assert "Struck" in run.call("note", {"strike": "docs live"})
    assert box.notes() == []
    result = run.call("task", {"result": "Docs are fine", "follow_up": "Check the FAQ"})
    assert result.startswith("Task 1 is done") and "Added the open task 2" in result
    assert box.tasks()[0]["state"] == "done"
    assert box.next_open()["text"] == "Check the FAQ"
    with pytest.raises(HelperError, match="finished already"):
        run.call("task", {"result": "again"})


def test_a_failed_task_and_a_run_without_one(project):
    box = store(project)
    box.add_task("Build it")
    run = HelperRun(box, 1)
    assert run.call("task", {"result": "No compiler", "failed": True}).startswith(
        "Task 1 is failed"
    )
    assert box.tasks()[0]["state"] == "failed"
    with pytest.raises(HelperError, match="no open task"):
        HelperRun(box, None).call("task", {"result": "x"})


def test_a_run_changes_at_most_a_few_notes(project):
    box = store(project)
    run = HelperRun(box, None)
    for number in range(MAX_NOTE_CHANGES):
        run.call("note", {"text": f"note {number}"})
    with pytest.raises(HelperError, match="At most 5"):
        run.call("note", {"text": "one more"})


def test_a_helper_tool_is_offered_only_in_its_run(project):
    box = Toolbox(project, AgentEvents())
    box.only = ("list_files",)
    assert [spec["name"] for spec in box.catalog] == ["list_files"]
    box.helper = HelperRun(store(project))
    assert [spec["name"] for spec in box.catalog] == ["list_files", "note", "task"]
    box.helper = None
    box.only = None
    assert "note" not in [spec["name"] for spec in box.catalog]
