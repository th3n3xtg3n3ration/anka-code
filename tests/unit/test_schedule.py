# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Repeated tasks."""

import sqlite3
from datetime import datetime

import pytest

from anka.execution.worker import TaskWorker
from anka.kernel.schedule import next_time
from anka.kernel.store import SUCCEEDED, TaskStore

NOON = datetime(2026, 3, 4, 12, 0).timestamp()  # A Wednesday.


@pytest.mark.parametrize(
    "rule, expected",
    [
        ("30m", datetime(2026, 3, 4, 12, 30)),
        ("1D", datetime(2026, 3, 5, 12, 0)),
        ("03:00", datetime(2026, 3, 5, 3, 0)),
        ("12:00", datetime(2026, 3, 5, 12, 0)),
        ("23:15", datetime(2026, 3, 4, 23, 15)),
        ("mon,fri 03:00", datetime(2026, 3, 6, 3, 0)),
        ("wed 9:00", datetime(2026, 3, 11, 9, 0)),
    ],
)
def test_rules(rule, expected):
    assert next_time(rule, NOON) == expected.timestamp()


@pytest.mark.parametrize("rule", ["", "1m", "25:00", "12:60", "someday 03:00", "0h", "every day"])
def test_wrong_rules_are_explained(rule):
    with pytest.raises(ValueError, match="time"):
        next_time(rule, NOON)


def make_due(store):
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE schedules SET next_at = 1")


async def test_a_missed_task_runs_once_and_never_twice_at_the_same_time(tmp_path):
    store = TaskStore(tmp_path / "tasks.db")
    plan = store.repeat(tmp_path, "Fix what broke", "03:00", 1.5)
    store.queue_due(tmp_path)
    assert store.list(tmp_path) == []
    make_due(store)
    store.queue_due(tmp_path / "other")
    store.queue_due(tmp_path)
    store.queue_due(tmp_path)
    make_due(store)
    store.queue_due(tmp_path)  # The first one still waits.
    [task] = store.list(tmp_path)
    assert (task.description, task.budget_usd, task.repeated) == ("Fix what broke", 1.5, True)

    ran = []

    class Executor:
        last_outcome = None

        async def execute_autonomous_task(self, *_args, **_kwargs):
            ran.append(self.nothing_is_fine)
            return True

    await TaskWorker(store, tmp_path, executor_factory=Executor).run()
    assert store.get(task.id).status == SUCCEEDED and ran == [True]
    make_due(store)
    store.queue_due(tmp_path)
    assert len(store.list(tmp_path)) == 2
    assert store.stop_repeating(plan.id) and not store.stop_repeating(plan.id)
    assert store.schedules(tmp_path) == []


def test_wrong_tasks_are_not_planned(tmp_path):
    store = TaskStore(tmp_path / "tasks.db")
    for task, rule, budget in ((" ", "1d", 1), ("x", "soon", 1), ("x", "1d", 0)):
        with pytest.raises(ValueError):
            store.repeat(tmp_path, task, rule, budget)
    assert store.schedules(tmp_path) == []
