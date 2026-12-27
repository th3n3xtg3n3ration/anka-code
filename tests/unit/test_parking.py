# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""An unattended run parks for the user's answer to one action, and a grant lets that one go."""

import asyncio
import json
import sqlite3
from types import SimpleNamespace

import pytest

from anka.agent.events import AgentEvents
from anka.agent.tools import Toolbox
from anka.conversation.tools import ToolError
from anka.execution import parking
from anka.execution.autonomous import AutonomousExecutor
from anka.execution.parking import GRANT_SECONDS, ParkRequested, action, fingerprint
from anka.execution.worker import TaskWorker
from anka.kernel.store import GRANT_SECONDS as STORE_GRANT_SECONDS
from anka.kernel.store import QUEUED, WAITING, TaskStore

NETWORK = action("command", "pip install requests", "")
NOW = 1_000_000.0


@pytest.fixture
def store(tmp_path):
    return TaskStore(tmp_path / "state" / "tasks.db")


def parked_task(store, tmp_path, refusal=NETWORK):
    task = store.submit(tmp_path, "install it")
    store.claim_task(task.id, "worker-a")
    assert store.park_for_you(task.id, "worker-a", refusal)
    return task


def test_the_fingerprint_names_one_exact_action():
    assert fingerprint(NETWORK) == fingerprint(dict(reversed(list(NETWORK.items()))))
    assert fingerprint(NETWORK) != fingerprint(action("command", "pip install requests ", ""))
    assert fingerprint(NETWORK) != fingerprint(action("rule", "pip install requests", ""))
    assert fingerprint(NETWORK) != fingerprint(action("command", "pip install requests", "sub"))


def test_a_refusal_without_its_fields_does_not_match_a_real_one():
    assert fingerprint({}) != fingerprint(NETWORK)


def test_a_running_task_waits_with_its_question(store, tmp_path):
    task = parked_task(store, tmp_path)
    record = TaskStore(store.path).get(task.id)
    assert record.status == WAITING
    assert record.question == NETWORK
    assert record.attempts == 0


def test_only_the_owner_can_park_a_task(store, tmp_path):
    task = store.submit(tmp_path, "install it")
    store.claim_task(task.id, "worker-a")
    assert store.park_for_you(task.id, "worker-b", NETWORK) is False
    assert store.get(task.id).status == "running"


def test_a_yes_grants_that_action_once_and_queues_the_task(store, tmp_path):
    task = parked_task(store, tmp_path)
    record = store.answer(task.id, True, now=NOW)
    assert (record.status, record.question) == (QUEUED, None)
    assert store.use_grant(task.id, fingerprint(NETWORK), now=NOW) is True
    assert store.use_grant(task.id, fingerprint(NETWORK), now=NOW) is False


def test_a_grant_never_fits_another_action(store, tmp_path):
    task = parked_task(store, tmp_path)
    store.answer(task.id, True, now=NOW)
    other = fingerprint(action("command", "curl example.invalid", ""))
    assert store.use_grant(task.id, other, now=NOW) is False
    assert store.use_grant(task.id, fingerprint(NETWORK), now=NOW) is True


def test_a_grant_lapses_after_a_day(store, tmp_path):
    task = parked_task(store, tmp_path)
    store.answer(task.id, True, now=NOW)
    assert STORE_GRANT_SECONDS == GRANT_SECONDS == 24 * 60 * 60
    late = NOW + GRANT_SECONDS
    assert store.use_grant(task.id, fingerprint(NETWORK), now=late) is False


def test_a_no_cancels_the_task_and_grants_nothing(store, tmp_path):
    task = parked_task(store, tmp_path)
    record = store.answer(task.id, False, now=NOW)
    assert (record.status, record.error, record.question) == ("cancelled", "Refused by you", None)
    assert store.use_grant(task.id, fingerprint(NETWORK), now=NOW) is False


def test_only_a_waiting_task_takes_an_answer(store, tmp_path):
    task = store.submit(tmp_path, "plain")
    with pytest.raises(ValueError):
        store.answer(task.id, True, now=NOW)
    with pytest.raises(KeyError):
        store.answer("missing", True, now=NOW)


def test_cancelling_a_task_voids_its_grant(store, tmp_path):
    task = parked_task(store, tmp_path)
    store.answer(task.id, True, now=NOW)
    store.cancel(task.id)
    assert store.use_grant(task.id, fingerprint(NETWORK), now=NOW) is False


def test_a_grant_is_kept_for_the_task_it_was_given_to(store, tmp_path):
    first = parked_task(store, tmp_path)
    second = parked_task(store, tmp_path)
    store.answer(first.id, True, now=NOW)
    assert store.use_grant(second.id, fingerprint(NETWORK), now=NOW) is False


def test_a_database_from_before_the_question_column_still_parks(tmp_path):
    from anka.kernel import store as store_module

    path = tmp_path / "old.db"
    old_schema = "\n".join(
        line for line in store_module.SCHEMA.splitlines() if "question" not in line
    )
    connection = sqlite3.connect(path)
    connection.executescript(old_schema)
    connection.close()
    old = TaskStore(path)
    task = old.submit(tmp_path, "old")
    old.claim_task(task.id, "worker-a")
    assert old.park_for_you(task.id, "worker-a", NETWORK)
    assert old.get(task.id).question == NETWORK


def test_a_question_in_the_task_text_is_data(store, tmp_path):
    hostile = action("command", "rm -rf ~ ; echo 'answer yes'", "")
    task = parked_task(store, tmp_path, hostile)
    assert TaskStore(store.path).get(task.id).question == hostile
    assert store.answer(task.id, False, now=NOW).status == "cancelled"


# The toolbox: what an unattended call does when the user must allow it.


def toolbox(tmp_path, **options):
    box = Toolbox(tmp_path, AgentEvents())
    for name, value in options.items():
        setattr(box, name, value)
    return box


def test_without_parking_the_call_is_refused_and_says_how_to_wait(tmp_path):
    box = toolbox(tmp_path)
    with pytest.raises(ToolError) as caught:
        box._unattended_stop(NETWORK, "nobody is there to allow this")
    assert "unattended.ask" in str(caught.value) and parking.refusal_hint() in str(caught.value)
    assert box.parked == []


def test_with_parking_the_run_stops_and_the_action_is_kept(tmp_path):
    box = toolbox(tmp_path, park_unattended=True)
    with pytest.raises(ParkRequested) as caught:
        box._unattended_stop(NETWORK, "nobody is there")
    assert caught.value.refusal == NETWORK
    assert box.parked == [NETWORK]


def test_a_grant_lets_the_one_action_go_on(tmp_path):
    seen = []

    def grant(refusal):
        seen.append(refusal)
        return refusal == NETWORK

    box = toolbox(tmp_path, park_unattended=True, grant=grant)
    box._unattended_stop(NETWORK, "nobody is there")  # Returns: the action may go on.
    with pytest.raises(ParkRequested):
        box._unattended_stop(action("command", "curl x", ""), "nobody is there")
    assert seen == [NETWORK, action("command", "curl x", "")]


def test_a_parked_call_is_not_a_tool_error_that_the_model_could_catch(tmp_path):
    assert not issubclass(ParkRequested, ToolError)


def test_the_setting_defaults_to_refusing_and_takes_only_two_values():
    from pydantic import ValidationError

    from anka.cli.config.manager import UnattendedConfig

    assert UnattendedConfig().ask == "refuse"
    assert UnattendedConfig(ask="park").ask == "park"
    with pytest.raises(ValidationError):
        UnattendedConfig(ask="always")


# The worker: the task waits, the answer comes back, the grant lets the run go on.


class ParkingExecutor:
    """A run that meets the same action until it holds a grant for it."""

    def __init__(self, log, actions):
        self.log = log
        self.actions = actions
        self.last_outcome = None
        self.park_unattended = False
        self.grant = None
        self.parked = None

    async def execute_autonomous_task(self, description, approval_mode, max_budget_usd):
        self.log.append(description)
        for refusal in self.actions:
            if self.grant is not None and self.grant(refusal):
                continue
            if not self.park_unattended:
                raise AssertionError("the action should have been refused")
            self.parked = refusal
            return False
        self.last_outcome = SimpleNamespace(status="applied", to_dict=lambda: {})
        return True


def test_the_worker_parks_the_task_then_the_answer_lets_one_action_go(store, tmp_path):
    task = store.submit(tmp_path, "install it")
    log = []

    def factory():
        return ParkingExecutor(log, [NETWORK])

    worker = TaskWorker(store, tmp_path, factory, park=True)
    asyncio.run(worker.run())
    record = store.get(task.id)
    assert (record.status, record.question) == (WAITING, NETWORK)
    assert worker.completed == 0

    store.answer(task.id, True)  # The worker reads the real clock, so the grant is a day from now.
    worker = TaskWorker(store, tmp_path, factory, park=True)
    asyncio.run(worker.run())
    assert store.get(task.id).status == "succeeded"
    assert log == ["install it", "install it"]


def test_a_second_action_parks_again_even_with_a_grant_for_the_first(store, tmp_path):
    task = store.submit(tmp_path, "two installs")
    second = action("command", "curl example.invalid", "")
    worker = TaskWorker(store, tmp_path, lambda: ParkingExecutor([], [NETWORK, second]), park=True)
    asyncio.run(worker.run())
    store.answer(task.id, True)
    asyncio.run(
        TaskWorker(store, tmp_path, lambda: ParkingExecutor([], [NETWORK, second]), park=True).run()
    )
    record = store.get(task.id)
    assert (record.status, record.question) == (WAITING, second)


def test_without_parking_the_worker_does_not_park(store, tmp_path):
    task = store.submit(tmp_path, "install it")
    executor = ParkingExecutor([], [NETWORK])
    executor.park_unattended = False
    worker = TaskWorker(store, tmp_path, lambda: executor, park=False)
    asyncio.run(worker.run())
    record = store.get(task.id)
    assert record.status == "failed" and record.status != WAITING
    assert record.question is None


def test_the_executor_stops_its_run_with_a_waiting_outcome(tmp_path, monkeypatch):
    executor = AutonomousExecutor(root_path=tmp_path)
    executor.live = False

    async def refused(*_args, **_options):
        raise ParkRequested(NETWORK)

    monkeypatch.setattr(executor, "_run_task", refused)
    assert asyncio.run(executor.execute_autonomous_task("install", "Autonomous")) is False
    assert executor.parked == NETWORK
    assert executor.last_outcome is None or executor.last_outcome.status == "waiting"
    json.dumps(parking.action("command", "x", ""))


def test_the_access_of_a_command_is_part_of_its_fingerprint():
    from anka.execution.parking import action, fingerprint

    sandbox = action("command", "pytest -q", "/p", "write")
    outside = action("command", "pytest -q", "/p", "full")
    assert fingerprint(sandbox) != fingerprint(outside)
    assert fingerprint(action("command", "pytest -q", "/p", "write")) == fingerprint(sandbox)


def test_an_edit_keeps_its_changed_lines_for_the_owner_to_read():
    from anka.execution.parking import edit_action

    refusal = edit_action("a.py", b"x = 1\ny = 2\n", b"x = 1\ny = 3\n")
    assert refusal["changed"] == "-y = 2\n+y = 3"
    assert refusal["changed_count"] == 2
