# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Every free source rests: the turn and the unattended task wait for the first to come back."""

import pytest
from pydantic import ValidationError

from anka.agent import engine
from anka.cli.config.manager import AnkaCLIConfig, UnattendedConfig
from anka.cli.free_notes import wait_text
from anka.execution.worker import TaskWorker
from anka.gateway import free
from anka.kernel.store import TaskStore
from tests.scripted import MODEL
from tests.unit.test_agent import make

BACK = 1_900_000_000.0


class Clock:
    """Time that only moves when the agent pauses, so no test waits for real."""

    def __init__(self, now):
        self.now = now
        self.pauses = []

    def __call__(self):
        return self.now

    async def pause(self, seconds):
        self.pauses.append(seconds)
        self.now += seconds


def waiting_agent(root, *replies, now=BACK - 600):
    agent, gateway, events = make(root, *replies)
    clock = Clock(now)
    agent.clock, agent.pause = clock, clock.pause
    waits = []
    events.free_wait = waits.append
    return agent, gateway, events, clock, waits


async def test_the_turn_waits_and_sends_the_same_request_again(tmp_path):
    rest = free.FreeRestError(BACK, "OpenRouter")
    agent, gateway, events, clock, waits = waiting_agent(tmp_path, rest, "Done.")
    report = await agent.run("hello", model=MODEL)
    assert report.text == "Done."
    assert clock.pauses == [600.0]
    assert len(gateway.requests) == 2
    assert gateway.requests[0].prompt == gateway.requests[1].prompt == ""
    assert gateway.requests[0].messages[-1].content == gateway.requests[1].messages[-1].content
    assert waits == [BACK, None]
    assert any("Esc stops the wait" in note for note in events.notes)


async def test_waiting_uses_up_no_attempt(tmp_path):
    rests = [free.FreeRestError(BACK + step, "OpenRouter") for step in range(8)]
    agent, gateway, _events, clock, _waits = waiting_agent(tmp_path, *rests, "Done.", now=BACK - 60)
    report = await agent.run("hello", model=MODEL)
    assert report.text == "Done."
    assert len(clock.pauses) == 8
    assert len(gateway.requests) == 9


async def test_a_wait_longer_than_the_limit_ends_the_task_at_once(tmp_path):
    agent, gateway, events, clock, waits = waiting_agent(
        tmp_path, free.FreeRestError(BACK, "OpenRouter"), "never sent", now=BACK - 7_200
    )
    agent.free_wait_limit = 3_600.0
    with pytest.raises(RuntimeError, match="unattended.wait_for_free_hours"):
        await agent.run("hello", model=MODEL)
    assert clock.pauses == [] and waits == [] and len(gateway.requests) == 1


async def test_zero_hours_means_no_waiting(tmp_path):
    agent, gateway, _events, clock, _waits = waiting_agent(
        tmp_path, free.FreeRestError(BACK, "OpenRouter"), "never sent", now=BACK - 600
    )
    agent.free_wait_limit = 0.0
    with pytest.raises(RuntimeError):
        await agent.run("hello", model=MODEL)
    assert clock.pauses == [] and len(gateway.requests) == 1


async def test_an_unattended_task_says_it_waits(tmp_path):
    agent, _gateway, events, _clock, _waits = waiting_agent(
        tmp_path, free.FreeRestError(BACK, "OpenRouter"), "Done."
    )
    agent.free_wait_unattended = True
    await agent.run("hello", model=MODEL)
    assert any("The task waits for them." in note for note in events.notes)
    assert not any("Esc" in note for note in events.notes)


def test_the_queue_shows_the_wait_and_the_setting_defaults_to_twelve_hours():
    assert "waits for free requests until" in wait_text(BACK)
    assert AnkaCLIConfig().unattended.wait_for_free_hours == 12
    with pytest.raises(ValidationError):
        UnattendedConfig(wait_for_free_hours=-1)


def test_the_wait_is_kept_across_a_restart(tmp_path):
    store = TaskStore(tmp_path / "state" / "tasks.db")
    store.submit(tmp_path, "one")
    task = store.claim_next(tmp_path, "worker-1")
    store.set_wait(task.id, "worker-1", BACK)
    assert TaskStore(store.path).get(task.id).wait_until == BACK
    store.set_wait(task.id, "worker-1", None)
    assert TaskStore(store.path).get(task.id).wait_until is None


async def test_the_worker_notes_the_wait_of_its_task(tmp_path):
    store = TaskStore(tmp_path / "state" / "tasks.db")
    store.submit(tmp_path, "one")
    seen = []

    class Waiting:
        last_outcome = None
        on_free_wait = None

        async def execute_autonomous_task(self, description, approval_mode, max_budget_usd):
            task_id = store.list(tmp_path)[0].id
            self.on_free_wait(BACK)
            seen.append(store.get(task_id).wait_until)
            self.on_free_wait(None)
            return True

    worker = TaskWorker(store, tmp_path, Waiting)
    await worker.run()
    assert seen == [BACK]
    assert store.list(tmp_path)[0].wait_until is None


async def test_the_pause_follows_the_clock_on_the_wall(monkeypatch):
    """A computer that slept for hours goes on at once instead of waiting the rest again."""
    now, slept = [1_000.0], []

    async def sleep(seconds):
        slept.append(seconds)
        now[0] += 7_200.0

    monkeypatch.setattr(engine.time, "time", lambda: now[0])
    monkeypatch.setattr(engine.asyncio, "sleep", sleep)
    await engine._pause(3_600.0)
    assert slept == [30.0]
