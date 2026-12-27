# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A rule with `unattended: false` stops every way work starts without the user, one test each.

Who could abuse it: a timer, a standing order, a web call, a held proposal or another session's
work that starts a change while nobody watches. Each entry is called with a stand-in that must not
be touched: if the refusal came late, the stand-in would fail the test. No model and no network.
"""

import asyncio
import io
from types import SimpleNamespace

import pytest
from rich.console import Console

from anka.agent.engine import Agent as Engine
from anka.agent.tools import UNATTENDED
from anka.cli import loop, webcall
from anka.cli.standing import Runner
from anka.company import rules
from anka.company.rules import Layer, Reading, Rules
from anka.conversation import inbox
from anka.execution.autonomous import AutonomousExecutor
from tests.unit.test_webcall import ring  # noqa: F401,F811 - the in-memory key store


@pytest.fixture
def no_unattended(monkeypatch):
    layer = Layer("company", Rules(unattended=False))
    monkeypatch.setattr(rules, "reading_for_run", lambda *a, **k: Reading([layer], [], []))


def _refused(text):
    return "does not allow" in text and "without you" in text


def test_a_turn_without_the_user_is_refused_before_anything_runs(no_unattended):
    report = asyncio.run(Engine.run(object(), "change the code", model="m", mode=UNATTENDED))
    assert report.status == "refused" and _refused(report.text)


def test_an_autonomous_run_is_refused_before_a_trajectory_opens(no_unattended):
    stand_in = SimpleNamespace(last_outcome=None)
    stand_in._open_trajectory = lambda *a: (_ for _ in ()).throw(AssertionError("opened"))
    done = asyncio.run(AutonomousExecutor.execute_autonomous_task(stand_in, "change the code"))
    assert done is False
    assert stand_in.last_outcome.status == "failed" and _refused(stand_in.last_outcome.error)


def test_a_plan_run_from_the_console_is_refused_before_a_copy_is_made(no_unattended):
    from anka.cli.specs import run_unattended

    def never_make():
        raise AssertionError("an executor was made")

    console = Console(file=io.StringIO(), force_terminal=False, width=200)
    done = asyncio.run(run_unattended(None, console, never_make))
    assert done is False
    assert _refused(console.file.getvalue())


def test_the_queue_takes_no_task_and_the_worker_stays_idle(no_unattended):
    from anka.execution.worker import TaskWorker

    class Store:
        def claim_next(self, *args):
            raise AssertionError("a queued task was claimed")

        def queue_due(self, *args):
            raise AssertionError("queue checked")

    worker = TaskWorker.__new__(TaskWorker)
    worker.store, worker.workspace, worker.owner = Store(), None, "test"
    asyncio.run(worker._work_through(False, 0.0))


def test_a_standing_order_does_not_run_and_the_user_is_told_once(no_unattended):
    told = []
    runner = Runner.__new__(Runner)
    runner.clock = lambda: 1.0
    runner.tell = told.append
    runner.paths = {}  # Reading an order file would fail: the refusal must come first.
    runner.tick()
    runner.tick()
    assert len(told) == 1 and _refused(told[0])


def test_a_timer_stops_instead_of_firing(no_unattended):
    fired, stopped = [], []

    class Timer:
        active = True
        request = "check the build"

        def due(self, busy):
            return True

        def fired(self):
            raise AssertionError("the timer fired")

        def stop(self, reason):
            self.active = False
            stopped.append(reason)

    async def one_poll(_seconds):
        return None

    asyncio.run(loop.run_timer(Timer(), lambda: False, lambda: 0.0, 5.0, fired.append, one_poll))
    assert fired == [] and len(stopped) == 1 and _refused(stopped[0])


def test_a_signed_web_call_is_refused_and_queues_nothing(
    no_unattended,
    ring,  # noqa: F811 - the in-memory key store
    tmp_path,
    monkeypatch,
):
    from tests.unit.test_webcall import _body, _headers, _state, _tasks

    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    project = tmp_path / "project"
    project.mkdir()
    secret = webcall.add("tracker", project)
    body = _body()
    headers = _headers(secret, body)
    with pytest.raises(webcall.Refused) as caught:
        webcall._accept("tracker", headers, body, _state(), None)
    assert caught.value.status == 403 and _refused(caught.value.reason)
    assert _tasks() == []


def test_yes_to_a_held_proposal_is_refused_and_it_stays_held(no_unattended, monkeypatch):
    from anka.cli import chat_team

    queued, dropped = [], []

    class Held:
        def find(self, number):
            return {
                "text": "fix it",
                "who": "a",
                "workspace": "/tmp/x",
                "created": 0,
                "app": "slack",
            }

        def drop(self, number):
            dropped.append(number)

    monkeypatch.setattr(chat_team, "submit_task", lambda *a, **k: queued.append(a) or "t1")
    answer = chat_team.decide(Held(), "approve", 1)
    assert _refused(answer) and queued == [] and dropped == []


def test_accepting_another_sessions_work_is_refused_and_it_stays_waiting(no_unattended, tmp_path):
    manager = SimpleNamespace(storage_dir=tmp_path)
    with pytest.raises(inbox.InboxError) as caught:
        inbox.accept(manager, "session-b", "0" * 32)
    assert _refused(str(caught.value))
