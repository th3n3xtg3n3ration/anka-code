"""Durable queue and unattended worker tests."""

import asyncio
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
    assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
