# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A waiting task tells the user once, names its task and its question, and takes the answer from
the window or the command line only."""

import asyncio
from types import SimpleNamespace

import pytest

from anka.cli.notify import Notifier
from anka.desktop.api import Api, Refused
from anka.execution import worker as worker_module
from anka.execution.parking import action, edit_action, question_sentence
from anka.execution.worker import TaskWorker
from anka.kernel.store import WAITING, TaskStore
from anka.screen.data import ScreenData
from tests.unit.test_parking import NETWORK, ParkingExecutor

EDIT = edit_action("shop/cart.py", b"old", b"new")


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))


class Recorder:
    """Stands for the notification program: every command it is given is kept."""

    def __init__(self):
        self.commands = []

    def __call__(self, command):
        self.commands.append(command)


@pytest.fixture
def sent(monkeypatch):
    monkeypatch.setattr(Notifier, "_desktop", lambda self, text: (["notify", text], False))
    return Recorder()


def record_for(description, question):
    return SimpleNamespace(description=description, question=question)


def test_a_waiting_task_is_one_sentence_with_its_name_and_question(sent, tmp_path):
    notifier = Notifier("desktop", tmp_path, start=sent)
    notifier.task_waiting(record_for("add tax to the cart", EDIT))
    assert len(sent.commands) == 1
    text = sent.commands[0][1]
    assert text.startswith(
        "Anka waits for you: add tax to the cart (it wants to change shop/cart.py)"
    )
    assert "\n" not in text


def test_a_command_question_is_named_too(sent, tmp_path):
    notifier = Notifier("desktop", tmp_path, start=sent)
    notifier.task_waiting(record_for("install", NETWORK))
    assert "it wants to do this: pip install requests" in sent.commands[0][1]


def test_only_the_desktop_gets_the_notice(sent, tmp_path):
    for how in ("terminal", "bell", "off"):
        notifier = Notifier(how, tmp_path, start=sent)
        notifier.task_waiting(record_for("install", NETWORK))
    assert sent.commands == []


def test_quiet_hours_do_not_hold_a_question(sent, tmp_path, monkeypatch):
    from anka.cli import notify

    monkeypatch.setattr(notify, "is_quiet", lambda *_args: True)  # Quiet hours, whatever the clock.
    notifier = Notifier("desktop", tmp_path, start=sent, quiet="22:00-08:00")
    notifier.task_waiting(record_for("install", NETWORK))
    assert len(sent.commands) == 1


def test_the_question_is_shown_plainly_whatever_it_holds(sent, tmp_path):
    hostile = action("command", "echo one\n\rtwo; $(rm -rf x)" + "y" * 300, "")
    notifier = Notifier("desktop", tmp_path, start=sent)
    notifier.task_waiting(record_for("a\nb " * 50, hostile))
    text = sent.commands[0][1]
    assert "\n" not in text and "\r" not in text
    assert len(text) < 400


def test_the_question_sentence_is_one_line():
    assert question_sentence({"kind": "edit", "path": "a\nb.py"}) == ("it wants to change a b.py")
    assert question_sentence({}) == "it wants to do this: "


def test_a_parked_task_tells_the_notifier_once(tmp_path, monkeypatch):
    monkeypatch.setattr(worker_module, "HEARTBEAT_SECONDS", 0.02)
    store = TaskStore(tmp_path / "state" / "tasks.db")
    task = store.submit(tmp_path, "install it")
    told = []

    class Notice:
        def task_waiting(self, record):
            told.append((record.id, record.status, record.question))

        def task_ended(self, record):
            told.append(("ended", record.id))

    log = []
    worker = TaskWorker(
        store, tmp_path, lambda: ParkingExecutor(log, [NETWORK]), park=True, notifier=Notice()
    )
    asyncio.run(worker.run())
    assert told == [(task.id, WAITING, NETWORK)]
    assert store.get(task.id).status == WAITING


def test_the_queue_lists_a_waiting_task_with_its_question(tmp_path):
    store = TaskStore()
    task = store.submit(tmp_path, "install it")
    store.claim_task(task.id, "worker-a")
    assert store.park_for_you(task.id, "worker-a", NETWORK)
    queue = ScreenData(tmp_path).queue()
    waiting = queue["columns"]["waiting"]
    assert [item["id"] for item in waiting] == [task.id]
    assert waiting[0]["status"] == WAITING
    assert "pip install requests" in waiting[0]["question"]
    assert queue["columns"]["failed"] == []


def test_the_window_answers_for_its_own_project_only(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    store = TaskStore()
    task = store.submit(root, "install it")
    store.claim_task(task.id, "worker-a")
    assert store.park_for_you(task.id, "worker-a", NETWORK)
    api = Api.__new__(Api)
    api._projects = {str(other): SimpleNamespace(root=other)}
    with pytest.raises(Refused):
        api._task_answer({"root": str(other), "task": task.id, "allow": True})
    assert store.get(task.id).status == WAITING
    api._projects = {str(root): SimpleNamespace(root=root)}
    with pytest.raises(Refused):
        api._task_answer({"root": str(root), "task": "task-missing", "allow": True})
    api._task_answer({"root": str(root), "task": task.id, "allow": True})
    assert store.get(task.id).status == "queued"


def test_anything_but_a_true_yes_is_a_no(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    store = TaskStore()
    task = store.submit(root, "install it")
    store.claim_task(task.id, "worker-a")
    assert store.park_for_you(task.id, "worker-a", NETWORK)
    api = Api.__new__(Api)
    api._projects = {str(root): SimpleNamespace(root=root)}
    api._task_answer({"root": str(root), "task": task.id, "allow": "yes"})
    assert store.get(task.id).status == "cancelled"
