# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A worker that is killed: its task is taken again, and nothing it wrote is left half done."""

import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

from anka.execution.autonomous import TaskOutcome
from anka.execution.checkpoint import CheckpointStore
from anka.execution.worker import TaskWorker
from anka.gateway import TaskUsage
from anka.kernel import store as store_module
from anka.kernel.store import FAILED, RUNNING, TaskStore

ROOT = Path(__file__).resolve().parents[2]

posix_only = pytest.mark.skipif(os.name != "posix", reason="a dead pid is only seen on POSIX")


class Applied:
    """An executor whose run ends with the change applied, and which writes nothing itself."""

    def __init__(self, log):
        self.log, self.last_outcome = log, None

    async def execute_autonomous_task(self, description, approval_mode, max_budget_usd):
        self.log.append(description)
        self.last_outcome = TaskOutcome(status="applied", usage=TaskUsage(cost_usd=0.0))
        return True


@pytest.fixture
def store(tmp_path):
    return TaskStore(tmp_path / "state" / "tasks.db")


def dead_owner() -> str:
    """The owner of a worker that has already exited, as the store writes it."""
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait()
    return store_module.owner_name(process.pid)


@posix_only
def test_killed_worker_gives_its_task_back_at_once(store, tmp_path):
    store.submit(tmp_path, "long task")
    assert store.claim_next(tmp_path, dead_owner()).description == "long task"
    # Without this a restarted worker would wait for the heartbeat to run out, a minute.
    again = store.claim_next(tmp_path, "restarted-worker")
    assert again.description == "long task"
    assert (again.attempts, again.interrupted) == (1, 1)


def test_live_worker_keeps_its_task(store, tmp_path):
    store.submit(tmp_path, "long task")
    assert store.claim_next(tmp_path, store_module.owner_name(os.getpid())) is not None
    assert store.claim_next(tmp_path, "another-worker") is None
    assert store.counts(tmp_path) == {RUNNING: 1}


@posix_only
def test_a_worker_of_another_computer_or_container_is_not_judged_by_its_pid(store, tmp_path):
    """Two of them may share the Anka folder; a pid of one says nothing in the other."""
    store.submit(tmp_path, "long task")
    pid, _computer, rest = dead_owner().split("-")
    assert store.claim_next(tmp_path, f"{pid}-elsewhere-{rest}") is not None
    assert store.claim_next(tmp_path, "another-worker") is None


def test_a_worker_that_fell_silent_counts_as_interrupted(store, tmp_path, monkeypatch):
    store.submit(tmp_path, "long task")
    store.claim_next(tmp_path, "silent-worker")
    monkeypatch.setattr(store_module, "HEARTBEAT_TIMEOUT_SECONDS", -1.0)
    # So the next worker takes back what the silent one may have written half.
    assert store.claim_next(tmp_path, "another-worker").interrupted == 1


@posix_only
def test_task_that_kills_its_worker_again_and_again_is_failed(store, tmp_path, monkeypatch):
    monkeypatch.setattr(store_module, "MAX_INTERRUPTIONS", 2)
    task = store.submit(tmp_path, "crashes every time")
    for _ in range(3):
        store.claim_next(tmp_path, dead_owner())
    assert store.claim_next(tmp_path, "restarted-worker") is None
    record = store.get(task.id)
    assert record.status == FAILED and "too often" in record.error


@posix_only
async def test_interrupted_apply_is_taken_back_before_the_task_runs(store, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "a.txt").write_text("old\n", encoding="utf-8")
    task = store.submit(project, "change a.txt")
    store.claim_next(project, dead_owner())
    # The worker died after writing a.txt, before it marked the task done.
    checkpoint = CheckpointStore(project).begin("change", task.id)
    checkpoint.write("a.txt", b"new\n")
    assert CheckpointStore(project).tagged(task.id)

    log = []
    worker = TaskWorker(store, project, lambda: Applied(log))
    record = store.claim_next(project, worker.owner)
    assert record.interrupted == 1
    await worker.run_task(record)

    assert (project / "a.txt").read_text(encoding="utf-8") == "old\n"
    assert log == ["change a.txt"]
    assert store.get(task.id).status == "succeeded"
    assert CheckpointStore(project).tagged(task.id) == []


def test_three_kills_and_the_task_still_ends_right(tmp_path):
    spec = importlib.util.spec_from_file_location("kill_try", ROOT / "tools" / "kill_try.py")
    kill_try = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(kill_try)
    started = time.monotonic()
    report = kill_try.run_seed(1, 3, False, folder=tmp_path / "run", quick=True)
    assert report["ok"], json.dumps(report, indent=1)
    # About 10 seconds on an idle machine; the limit is wide because the machine may be busy.
    assert time.monotonic() - started < 60


def test_a_queue_of_an_older_version_can_be_looked_at(store, tmp_path):
    store.submit(tmp_path, "long task")
    connection = sqlite3.connect(store.path)
    for name in ("wait_until", "interrupted"):
        connection.execute(f"ALTER TABLE tasks DROP COLUMN {name}")
    connection.commit()
    connection.close()
    [task] = TaskStore.open_read_only(store.path).list(tmp_path)
    assert (task.wait_until, task.interrupted) == (None, 0)
