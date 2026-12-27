# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Pausing and resuming queued and running tasks."""

import asyncio
import sqlite3

import pytest

from anka.execution import worker as worker_module
from anka.execution.autonomous import TaskOutcome
from anka.execution.worker import TaskWorker
from anka.gateway import TaskUsage
from anka.kernel import store as store_module
from anka.kernel.store import PAUSED, QUEUED, TaskStore


class FakeExecutor:
    """Runs one attempt: it may write its change first (``applied``) and then block."""

    def __init__(self, log, applied=False, block=False, cost=0.0):
        self.log = log
        self.applied = applied
        self.block = block
        self.cost = cost
        self.last_outcome = None

    async def execute_autonomous_task(self, description, approval_mode, max_budget_usd):
        self.log.append(description)
        self.last_outcome = TaskOutcome(
            status="applied" if self.applied else "failed",
            usage=TaskUsage(cost_usd=self.cost),
        )
        if self.block:
            await asyncio.sleep(60)
        return True


async def wait_for_state(store, task_id, state, limit=10_000):
    """Yield to the event loop until the task reaches ``state``; no clock is involved."""
    for _ in range(limit):
        if store.get(task_id).status == state:
            return
        await asyncio.sleep(0)
    raise AssertionError(f"the task never became {state}")


@pytest.fixture
def store(tmp_path):
    return TaskStore(tmp_path / "state" / "tasks.db")


@pytest.fixture
def fast_heartbeat(monkeypatch):
    monkeypatch.setattr(worker_module, "HEARTBEAT_SECONDS", 0.02)


def test_a_queued_task_waits_while_paused(store, tmp_path):
    task = store.submit(tmp_path, "later")
    assert store.pause(task.id).status == PAUSED
    log = []
    asyncio.run(TaskWorker(store, tmp_path, lambda: FakeExecutor(log)).run())
    assert log == []
    assert store.get(task.id).status == PAUSED


def test_resume_puts_a_paused_task_back_in_the_queue(store, tmp_path):
    task = store.submit(tmp_path, "later")
    store.pause(task.id)
    assert store.resume(task.id).status == QUEUED
    log = []
    asyncio.run(TaskWorker(store, tmp_path, lambda: FakeExecutor(log)).run())
    assert log == ["later"]
    assert store.get(task.id).status == "succeeded"


def test_a_paused_task_can_be_cancelled(store, tmp_path):
    task = store.submit(tmp_path, "later")
    store.pause(task.id)
    assert store.cancel(task.id).status == "cancelled"


def test_pausing_a_finished_task_changes_nothing(store, tmp_path):
    task = store.submit(tmp_path, "done")
    store.cancel(task.id)
    assert store.pause(task.id).status == "cancelled"
    assert store.resume(task.id).status == "cancelled"


def test_an_unknown_task_is_refused(store):
    with pytest.raises(KeyError):
        store.pause("missing")
    with pytest.raises(KeyError):
        store.resume("missing")


async def wait_for_executor(log, limit=10_000):
    """The executor writes its description to ``log`` when its attempt starts."""
    for _ in range(limit):
        if log:
            return
        await asyncio.sleep(0)
    raise AssertionError("the attempt never started")


def test_a_running_task_stops_and_waits_as_paused(store, tmp_path, fast_heartbeat):
    task = store.submit(tmp_path, "long")
    log = []
    worker = TaskWorker(store, tmp_path, lambda: FakeExecutor(log, block=True))

    async def scenario():
        running = asyncio.ensure_future(worker.run())
        await wait_for_state(store, task.id, "running")
        store.pause(task.id)
        await asyncio.wait_for(running, timeout=5)

    asyncio.run(scenario())
    record = TaskStore(store.path).get(task.id)
    # Its attempt does not count, and nothing was written, so it is not marked as failed.
    assert (record.status, record.attempts, record.finished_at) == (PAUSED, 0, None)
    assert record.cancel_requested is False


def test_a_paused_attempt_still_counts_its_cost(store, tmp_path, fast_heartbeat):
    task = store.submit(tmp_path, "long", budget_usd=5.0)
    log = []
    worker = TaskWorker(store, tmp_path, lambda: FakeExecutor(log, block=True, cost=1.25))

    async def scenario():
        running = asyncio.ensure_future(worker.run())
        await wait_for_state(store, task.id, "running")
        await wait_for_executor(log)
        store.pause(task.id)
        await asyncio.wait_for(running, timeout=5)

    asyncio.run(scenario())
    assert store.get(task.id).status == PAUSED
    assert worker.spent_usd == pytest.approx(1.25)


def test_a_pause_after_the_change_was_written_lets_the_task_succeed(
    store, tmp_path, fast_heartbeat
):
    task = store.submit(tmp_path, "long")
    log = []
    worker = TaskWorker(store, tmp_path, lambda: FakeExecutor(log, applied=True, block=True))

    async def scenario():
        running = asyncio.ensure_future(worker.run())
        await wait_for_state(store, task.id, "running")
        await wait_for_executor(log)
        store.pause(task.id)
        await asyncio.wait_for(running, timeout=5)

    asyncio.run(scenario())
    assert store.get(task.id).status == "succeeded"


def test_a_cancel_wins_over_a_pause(store, tmp_path, fast_heartbeat):
    task = store.submit(tmp_path, "long")
    log = []
    worker = TaskWorker(store, tmp_path, lambda: FakeExecutor(log, block=True))

    async def scenario():
        running = asyncio.ensure_future(worker.run())
        await wait_for_state(store, task.id, "running")
        await wait_for_executor(log)
        store.pause(task.id)
        store.cancel(task.id)
        await asyncio.wait_for(running, timeout=5)

    asyncio.run(scenario())
    assert store.get(task.id).status == "cancelled"


def test_a_pause_not_yet_taken_effect_is_withdrawn_by_resume(store, tmp_path):
    task = store.submit(tmp_path, "long")
    store.pause(task.id)
    store.resume(task.id)
    assert store.get(task.id).status == QUEUED
    # Heartbeats of a running task see the pause only while it is requested.
    store.claim_task(task.id, "worker-a")
    store.pause(task.id)
    assert store.heartbeat(task.id, "worker-a") is False
    store.resume(task.id)
    assert store.heartbeat(task.id, "worker-a") is True


def test_a_paused_task_survives_a_restart_of_the_store(store, tmp_path):
    task = store.submit(tmp_path, "later")
    store.pause(task.id)
    assert TaskStore(store.path).get(task.id).status == PAUSED


def test_a_database_from_before_the_pause_column_still_pauses(tmp_path):
    path = tmp_path / "old.db"
    old_schema = "\n".join(
        line for line in store_module.SCHEMA.splitlines() if "pause_requested" not in line
    )
    connection = sqlite3.connect(path)
    connection.executescript(old_schema)
    connection.commit()
    connection.close()
    old = TaskStore(path)
    task = old.submit(tmp_path, "old task")
    assert old.pause(task.id).status == PAUSED
