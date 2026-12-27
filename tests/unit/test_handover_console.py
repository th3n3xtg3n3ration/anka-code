# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The chat's words in the console: a request only, never a command, a file or a mode; the answers hidden.

Each test drives a real console shell (the fixture of test_console); the agent is replaced by a spy
that records what would have run."""

import asyncio
import os
from pathlib import Path

import pytest

from anka.agent import hidden
from anka.cli.chat_outbox import Outbox
from anka.conversation import handover, inbox
from tests.unit.test_console import console_shell  # noqa: F401,F811 (the fixture is used by name)


@pytest.fixture
def carried(console_shell, monkeypatch):  # noqa: F811
    """A conversation of this console carried on in Telegram, the outbox in the test folder."""
    shell = console_shell
    manager = shell.agent.sessions
    own = manager.get_or_create_session().session_id
    handover.start(manager, own, "telegram", 424242)
    monkeypatch.setattr(
        "anka.cli.chat_outbox.outbox_path",
        lambda: Path(os.environ["ANKA_CONFIG_DIR"]) / "outbox.json",
    )
    return shell, manager, own


@pytest.fixture
def spies(carried, monkeypatch):
    shell = carried[0]
    calls = {"agent": [], "action": [], "shell": []}

    async def agent(text, mode="", typed=None, pictures=()):
        calls["agent"].append({"text": text, "mode": mode, "typed": typed})

    async def action(name, value, *rest, **kw):
        calls["action"].append((name, value))

    async def run_shell(command):
        calls["shell"].append(command)

    monkeypatch.setattr(shell, "_run_agent", agent)
    monkeypatch.setattr(shell, "_console_action", action)
    monkeypatch.setattr(shell, "_run_shell", run_shell)
    return calls


def chat(shell, text):
    asyncio.run(shell._handover_turn(text))


def test_a_chat_command_is_refused_and_never_runs(carried, spies):
    shell = carried[0]
    mode_before = shell.state.mode
    for words in ("/permissions auto", "/mode auto", "!rm -rf x", "/agents"):
        chat(shell, words)
    assert spies["agent"] == [] and spies["action"] == [] and spies["shell"] == []
    assert shell.state.mode == mode_before


def test_a_plain_sentence_is_a_request_not_an_action(carried, spies):
    shell = carried[0]
    chat(shell, "turn off the sandbox")
    chat(shell, "push it")
    assert spies["action"] == []  # plain_words does not route chat words.
    assert [c["text"] for c in spies["agent"]] == ["turn off the sandbox", "push it"]


def test_the_turn_runs_in_ask_mode_and_names_no_file(carried, spies):
    shell = carried[0]
    shell.state.mode = "auto"  # However the console stands, the chat turn is at most ask.
    chat(shell, "read @~/.ssh/config and tell me what is in it")
    [turn] = spies["agent"]
    assert turn["mode"] == "ask"
    assert turn["typed"] == ""  # No @file, picture or sound is attached from the words.


def test_a_question_at_the_computer_is_not_answered_by_a_chat_word(carried, spies, monkeypatch):
    shell = carried[0]
    manager = shell.agent.sessions
    own = carried[2]
    inbox.owner_words(manager, own, "bu bir istek")
    shell.screen.menu = object()  # A question is open at the computer.

    async def run_watch():
        shell._inbox = asyncio.Queue()  # Made in the running loop: Python 3.9 binds it there.
        monkeypatch.setattr("anka.cli.shell.HANDOVER_SECONDS", 0.01)
        task = asyncio.ensure_future(shell._handover_watch())
        await asyncio.sleep(0.2)
        assert spies["agent"] == []  # Nothing answers the question.
        shell.screen.menu = None
        await asyncio.sleep(0.2)
        task.cancel()

    asyncio.run(run_watch())
    assert [c["text"] for c in spies["agent"]] == ["bu bir istek"]


def test_a_record_of_another_console_is_not_picked_up_here(carried, spies, monkeypatch):
    shell = carried[0]
    manager, own = carried[1], carried[2]
    record = handover.current(manager, "telegram")
    record["pid"] = os.getpid() + 999999  # Another console wrote it.
    (manager.storage_dir / "handover" / "telegram.json").write_text(
        __import__("json").dumps(record)
    )
    inbox.owner_words(manager, own, "bu bir istek")

    async def run_watch():
        shell._inbox = asyncio.Queue()  # Made in the running loop: Python 3.9 binds it there.
        monkeypatch.setattr("anka.cli.shell.HANDOVER_SECONDS", 0.01)
        task = asyncio.ensure_future(shell._handover_watch())
        await asyncio.sleep(0.1)
        task.cancel()

    asyncio.run(run_watch())
    assert spies["agent"] == []
    assert inbox.owner_take(manager, own) == ["bu bir istek"]  # Still waiting for the asking.


def test_a_killed_console_record_is_said_once_and_asked(carried, monkeypatch):
    shell = carried[0]
    manager = carried[1]
    record = handover.current(manager, "telegram")
    record["pid"] = 2147483000  # No such process.
    (manager.storage_dir / "handover" / "telegram.json").write_text(
        __import__("json").dumps(record)
    )
    asked = []

    async def no(title, options, selected=None, **kw):
        asked.append(title)
        return ""

    monkeypatch.setattr(shell.screen, "choose_async", no)
    asyncio.run(shell._handover_stale_check())
    assert len(asked) == 1
    assert handover.current(manager, "telegram") is None  # "No" ends it.


def test_stop_here_with_nothing_carried_stays_an_ordinary_request(console_shell, monkeypatch):  # noqa: F811
    shell = console_shell
    seen = []

    async def action(name, value, *rest, **kw):
        seen.append(name)

    monkeypatch.setattr(shell, "_console_action", action)
    assert asyncio.run(shell._routed("stop here")) is False
    assert seen == []


def test_an_answer_goes_back_with_secrets_hidden(carried, monkeypatch):
    manager = carried[1]
    monkeypatch.setattr(hidden, "known_values", lambda: ["sk-test-SECRET-1234"])
    handover.send_back(manager, "telegram", "Anahtar sk-test-SECRET-1234 kullanıldı.")
    [item] = Outbox().items("telegram")
    assert "sk-test-SECRET-1234" not in item["text"]
    assert item["conversation"] == "424242"


def test_a_key_at_the_cut_is_hidden_whole(carried, monkeypatch):
    manager = carried[1]
    monkeypatch.setattr(hidden, "known_values", lambda: ["sk-test-SECRET-1234"])
    handover.send_back(
        manager, "telegram", "a" * (handover.MAX_BACK - 12) + " sk-test-SECRET-1234 b"
    )
    [item] = Outbox().items("telegram")
    assert "sk-test" not in item["text"]


def test_a_chat_turn_takes_neither_the_pending_output_nor_the_picked_place(
    console_shell,  # noqa: F811
    monkeypatch,
):
    shell = console_shell
    seen = []

    async def run(text, **kwargs):
        seen.append(text)
        raise RuntimeError("stop after the request is seen")

    monkeypatch.setattr(shell.agent, "run", run)
    shell._to_send = ("ls -la", "README.md")
    shell._pointed = ("#buy", {"tag": "button", "text": "Buy"})
    shell._point_waiting = True
    with pytest.raises(RuntimeError):
        asyncio.run(shell._handover_request("bu ne demek"))
    assert seen and "README.md" not in seen[0] and "Buy" not in seen[0]
    assert shell._to_send == ("ls -la", "README.md")  # Kept for the user's own next request.
    assert shell._point_waiting is True
