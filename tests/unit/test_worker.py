# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Durable queue and unattended worker tests."""

import asyncio
import os
import stat

import pytest

from anka.execution import worker as worker_module
from anka.execution.autonomous import TaskOutcome
from anka.execution.worker import TaskWorker
from anka.gateway import TaskUsage
from anka.kernel import store as store_module
from anka.kernel.store import TaskStore


class FakeExecutor:
    def __init__(self, statuses, log, cost=0.0, block=False):
        self.statuses = statuses
        self.log = log
        self.cost = cost
        self.block = block
        self.last_outcome = None

    async def execute_autonomous_task(self, description, approval_mode, max_budget_usd):
        self.log.append((description, approval_mode, max_budget_usd))
        self.last_outcome = TaskOutcome(status="failed", usage=TaskUsage(cost_usd=self.cost))
        if self.block:
            await asyncio.sleep(60)
        self.last_outcome.status = self.statuses.pop(0)
        if self.last_outcome.status == "failed":
            self.last_outcome.error = "tests failed"
        return self.last_outcome.succeeded


@pytest.fixture
def store(tmp_path):
    return TaskStore(tmp_path / "state" / "tasks.db")


async def test_worker_drains_queue_in_order_and_survives_failures(store, tmp_path):
    for name in ("one", "two", "three"):
        store.submit(tmp_path, name)
    statuses, log = ["applied", "failed", "applied"], []
    worker = TaskWorker(store, tmp_path, lambda: FakeExecutor(statuses, log))

    await worker.run()

    assert [entry[0] for entry in log] == ["one", "two", "three"]
    records = TaskStore(store.path).list(tmp_path)
    assert [record.status for record in records] == ["succeeded", "failed", "succeeded"]
    assert records[1].error == "tests failed"
    assert (worker.completed, worker.failed) == (2, 1)


async def test_total_budget_stops_the_worker_and_caps_each_task(store, tmp_path):
    for name in ("one", "two", "three"):
        store.submit(tmp_path, name, budget_usd=5.0)
    log = []
    worker = TaskWorker(
        store, tmp_path, lambda: FakeExecutor(["applied"], log, cost=3.0), max_total_usd=4.0
    )
    await worker.run()
    assert [entry[2] for entry in log] == [4.0, 1.0]
    assert store.counts(tmp_path) == {"succeeded": 2, "queued": 1}


class Together:
    """Executors that wait until enough of them run at the same time."""

    def __init__(self, needed, cost=0.0):
        self.needed, self.cost = needed, cost
        self.running, self.most, self.budgets = 0, 0, []
        self.last_outcome = None

    def __call__(self):
        twin = Together.__new__(Together)
        twin.shared, twin.last_outcome = self, None
        return twin

    async def execute_autonomous_task(self, _description, approval_mode, max_budget_usd):
        shared = self.shared
        shared.budgets.append(max_budget_usd)
        shared.running += 1
        shared.most = max(shared.most, shared.running)
        for _ in range(100):
            if shared.most >= shared.needed:
                break
            await asyncio.sleep(0.01)
        self.last_outcome = TaskOutcome(status="applied", usage=TaskUsage(cost_usd=shared.cost))
        await asyncio.sleep(0.02)
        shared.running -= 1
        return True


async def test_tasks_run_side_by_side_up_to_the_limit(store, tmp_path):
    for number in range(5):
        store.submit(tmp_path, f"task {number}")
    executors, started = Together(needed=3), []
    worker = TaskWorker(
        store,
        tmp_path,
        executors,
        parallel=3,
        on_started=lambda task, _executor: started.append(task.description),
    )
    await worker.run()
    assert executors.most == 3 and worker.completed == 5
    assert started == [f"task {number}" for number in range(5)]


async def test_parallel_tasks_cannot_promise_the_same_money_twice(store, tmp_path):
    for name in ("one", "two", "three"):
        store.submit(tmp_path, name, budget_usd=5.0)
    executors = Together(needed=2, cost=1.0)
    worker = TaskWorker(store, tmp_path, executors, max_total_usd=8.0, parallel=2)
    await worker.run()
    assert executors.budgets[:2] == [5.0, 3.0] and worker.spent_usd <= 8.0


async def test_stopping_gives_every_parallel_task_back(store, tmp_path):
    for name in ("one", "two", "three"):
        store.submit(tmp_path, name)
    worker = TaskWorker(store, tmp_path, lambda: FakeExecutor([], [], block=True), parallel=2)
    running = asyncio.ensure_future(worker.run())
    while store.counts(tmp_path).get("running", 0) < 2:
        await asyncio.sleep(0.01)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    assert store.counts(tmp_path) == {"queued": 3}


async def test_running_task_can_be_cancelled(store, tmp_path, monkeypatch):
    monkeypatch.setattr(worker_module, "HEARTBEAT_SECONDS", 0.02)
    task = store.submit(tmp_path, "long")
    worker = TaskWorker(store, tmp_path, lambda: FakeExecutor([], [], block=True))
    running = asyncio.ensure_future(worker.run())
    await asyncio.sleep(0.1)
    assert store.cancel(task.id).cancel_requested
    await asyncio.wait_for(running, timeout=5)
    assert store.get(task.id).status == "cancelled"


async def test_stopping_the_worker_requeues_its_task(store, tmp_path):
    task = store.submit(tmp_path, "long")
    worker = TaskWorker(store, tmp_path, lambda: FakeExecutor([], [], block=True))
    running = asyncio.ensure_future(worker.run())
    await asyncio.sleep(0.1)
    running.cancel()
    await asyncio.gather(running, return_exceptions=True)
    record = store.get(task.id)
    assert (record.status, record.attempts) == ("queued", 0)


def test_only_one_task_runs_per_workspace(store, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    store.submit(tmp_path, "one")
    store.submit(tmp_path, "two")
    store.submit(other, "elsewhere")
    assert store.claim_next(tmp_path, "a").description == "one"
    assert store.claim_next(tmp_path, "b") is None
    assert store.claim_next(other, "b").description == "elsewhere"


def test_crashed_task_is_retried_once_then_failed(store, tmp_path, monkeypatch):
    task = store.submit(tmp_path, "crashes")
    monkeypatch.setattr(store_module, "HEARTBEAT_TIMEOUT_SECONDS", -1.0)
    assert store.claim_next(tmp_path, "a").attempts == 1
    assert store.claim_next(tmp_path, "b").attempts == 2
    # The first worker comes back late and must not overwrite the new owner's run.
    store.finish(task.id, "a", "succeeded")
    assert store.get(task.id).status == "running"
    assert store.claim_next(tmp_path, "c") is None
    assert store.get(task.id).status == "failed"


def test_idempotency_key_and_private_file(store, tmp_path):
    first = store.submit(tmp_path, "task", idempotency_key="k")
    assert store.submit(tmp_path, "task", idempotency_key="k").id == first.id
    assert os.name == "nt" or stat.S_IMODE(store.path.stat().st_mode) == 0o600


async def test_a_listed_worker_takes_only_its_own_tasks_and_leaves_the_rest(store, tmp_path):
    mine = store.submit(tmp_path, "mine")
    store.submit(tmp_path, "someone else's")
    statuses, log = ["applied"], []
    worker = TaskWorker(
        store, tmp_path, lambda: FakeExecutor(statuses, log), only=lambda: [mine.id]
    )
    await worker.run()
    assert [entry[0] for entry in log] == ["mine"]
    assert store.get(mine.id).status == "succeeded"
    assert store.counts(tmp_path) == {"succeeded": 1, "queued": 1}


async def test_a_listed_worker_never_takes_a_task_another_worker_holds(store, tmp_path):
    mine = store.submit(tmp_path, "mine")
    store.claim_next(tmp_path, "9999-other-owner")  # Another worker runs in this project now.
    log = []
    worker = TaskWorker(store, tmp_path, lambda: FakeExecutor([], log), only=lambda: [mine.id])
    await worker.run()
    assert log == [] and store.get(mine.id).status == "running"
