# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Background sessions of an open console: its own conversation's tasks, one at a time, reported."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from anka.company import rules as company_rules
from anka.conversation import background, inbox, talk_tools
from anka.conversation.session import SessionManager
from anka.execution.autonomous import TaskOutcome
from anka.gateway import TaskUsage
from anka.kernel.store import TaskStore


class FakeExecutor:
    """Runs like the autonomous executor: a result that says applied, failed or planned."""

    def __init__(self, log, statuses):
        self.log, self.statuses, self.last_outcome = log, statuses, None

    async def execute_autonomous_task(self, description, approval_mode, max_budget_usd):
        self.log.append(description)
        status = self.statuses.pop(0)
        self.last_outcome = TaskOutcome(
            status=status,
            usage=TaskUsage(cost_usd=0.25),
            error=None if status == "applied" else "no",
        )
        await asyncio.sleep(0)
        return status == "applied"


@pytest.fixture
def manager(tmp_path):
    return SessionManager(tmp_path / "sessions")


@pytest.fixture
def store(tmp_path):
    return TaskStore(tmp_path / "tasks.db")


def started(manager, store, workspace, title, work="write it"):
    return talk_tools.start(manager, "session-a", workspace, title, work, 0.5, store)


async def wait_until_done(store, ids, limit=200):
    """The console keeps watching for more; a test waits until these sessions have ended."""
    for _ in range(limit):
        if all(store.get(item).status not in ("queued", "running") for item in ids):
            return
        await asyncio.sleep(0.02)
    raise AssertionError("the background sessions did not end")


async def test_a_console_runs_only_the_sessions_its_conversation_started(manager, store, tmp_path):
    mine = started(manager, store, tmp_path, "Docs", "write the README")
    theirs = store.submit(tmp_path, "someone else's work", 0.5)
    log, lines = [], []
    runner = background.Background(
        manager,
        "session-a",
        tmp_path,
        store,
        on_line=lambda title, record: lines.append((title, record.status)),
        executor_factory=lambda: FakeExecutor(log, ["applied"]),
    )
    assert runner.waiting() == [mine] and runner.ensure() == ""
    await wait_until_done(store, [mine])
    assert store.get(mine).status == "succeeded"
    assert store.get(theirs.id).status == "queued"  # Not this conversation's: left for anka work.
    assert log == ["Docs: write the README"] and lines == [("Docs", "succeeded")]


async def test_one_session_at_a_time_and_each_outcome_is_reported_to_the_inbox(
    manager, store, tmp_path
):
    first = started(manager, store, tmp_path, "Docs", "write the README")
    second = started(manager, store, tmp_path, "Tests", "fix the login test")
    outcomes = [
        "applied",
        "failed",
    ]  # Shared by the executors: the first task applies, the second fails.
    runner = background.Background(
        manager,
        "session-a",
        tmp_path,
        store,
        executor_factory=lambda: FakeExecutor([], outcomes),
    )
    runner.ensure()
    await wait_until_done(store, [first, second])
    assert store.get(first).status == "succeeded" and store.get(second).status == "failed"
    waiting = sorted(
        (tmp_path / "sessions" / inbox.FOLDER / "session-a" / "waiting").glob("*.json")
    )
    reports = [json.loads(path.read_text(encoding="utf-8")) for path in waiting]
    assert [item["kind"] for item in reports] == ["report", "report"]
    assert all(item["origin"] == "program" and item["from"] == "session-a" for item in reports)
    texts = sorted(item["text"] for item in reports)
    done = [text for text in texts if text.startswith("Docs: succeeded")]
    failed = [text for text in texts if text.startswith("Tests: failed")]
    assert len(done) == 1 and "already" in done[0] and "cost $0.2500" in done[0]
    assert len(failed) == 1 and "not applied" in failed[0] and "/queue show" in failed[0]


def test_a_company_rule_against_unattended_runs_keeps_the_sessions_queued(
    manager, store, tmp_path, monkeypatch
):
    mine = started(manager, store, tmp_path, "Docs")
    monkeypatch.setattr(company_rules, "unattended_allowed", lambda: False)
    runner = background.Background(
        manager, "session-a", tmp_path, store, executor_factory=lambda: FakeExecutor([], [])
    )
    assert runner.ensure() == "The sessions wait: the company rules do not allow unattended runs."
    assert not runner.running() and store.get(mine).status == "queued"


async def test_closing_the_console_gives_the_running_session_back_and_says_what_waits(
    manager, store, tmp_path
):
    running = started(manager, store, tmp_path, "Long")
    started(manager, store, tmp_path, "Later")

    class Stuck(FakeExecutor):
        async def execute_autonomous_task(self, description, approval_mode, max_budget_usd):
            self.log.append(description)
            await asyncio.sleep(60)

    log = []
    runner = background.Background(
        manager, "session-a", tmp_path, store, executor_factory=lambda: Stuck(log, [])
    )
    runner.ensure()
    for _ in range(100):
        if log:
            break
        await asyncio.sleep(0.02)
    assert await runner.close() == 2  # Both still wait: the running one was given back.
    assert store.get(running).status == "queued"
    assert not runner.running()


def test_the_outcome_line_says_what_changed_and_how_to_take_it_over(store, tmp_path):
    record = store.submit(tmp_path, "x", 0.5)
    claimed = store.claim_next(tmp_path, "owner")
    store.finish(
        claimed.id,
        "owner",
        "succeeded",
        None,
        {"status": "applied", "files": ["a.py"], "validation": "passed", "cost_usd": 0.1},
    )
    text = background.outcome_text("Docs", store.get(record.id))
    assert "Docs: succeeded" in text and "changed 1: a.py" in text and "tests: passed" in text
    assert "already" in text


def test_a_session_whose_console_was_killed_waits_again_for_the_next_console(
    manager, store, tmp_path
):
    from anka.kernel import store as store_module

    task = started(manager, store, tmp_path, "Docs", "write the README")
    dead = f"999999-{store_module._computer()}-deadbeef"  # A worker of a process that is gone.
    assert store.claim_task(task, dead) is not None  # The console took it, then was killed.
    runner = background.Background(manager, "session-a", tmp_path, store)
    assert runner.waiting() == [task]
    assert store.get(task).status == "queued"


async def test_sessions_run_side_by_side_only_as_far_as_the_setting_allows(
    manager, store, tmp_path
):
    tasks = [started(manager, store, tmp_path, f"S{number}") for number in range(3)]
    running, most = [0], [0]

    class Slow(FakeExecutor):
        async def execute_autonomous_task(self, description, approval_mode, max_budget_usd):
            running[0] += 1
            most[0] = max(most[0], running[0])
            await asyncio.sleep(0.05)
            running[0] -= 1
            self.last_outcome = TaskOutcome(status="applied", usage=TaskUsage(cost_usd=0.0))
            return True

    runner = background.Background(
        manager, "session-a", tmp_path, store, executor_factory=lambda: Slow([], []), parallel=2
    )
    runner.ensure()
    await wait_until_done(store, tasks)
    assert most[0] == 2  # Two at once, not three.


def test_a_session_stopped_after_writing_says_its_changes_are_kept():
    record = SimpleNamespace(
        id="task-1",
        status="cancelled",
        error="Cancelled while running",
        result={"files": ["README.md"], "kept": True},
    )
    line = background.outcome_text("Belge", record)
    assert "changed 1: README.md" in line
    assert "kept as the project's last task" in line
