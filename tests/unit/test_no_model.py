# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""With no model ready: the ways on, and the sentence that waits for one."""

import asyncio
from types import SimpleNamespace

from anka.cli import no_model
from anka.models import refusals
from tests.unit.test_console import console_shell  # noqa: F401


class Box:
    def __init__(self):
        self.text = ""

    def insert_text(self, text):
        self.text += text


class FakeShell:
    def __init__(self, choice, ready_after=False):
        self.console = SimpleNamespace(print=lambda *a, **k: None)
        self.screen = SimpleNamespace(buffer=Box(), choose_async=self._choose)
        self.root_path = SimpleNamespace()
        self.choice = choice
        self.ready_after = ready_after
        self.logins = []

    async def _choose(self, *args, **kwargs):
        self.asked = args[0]
        return self.choice

    async def _command_login(self, provider):
        self.logins.append(provider)
        self.ready_after = True

    def _has_usable_model(self):
        return self.ready_after


def run(shell, text="what is in this project"):
    return asyncio.run(no_model.ask(shell, text))


def test_the_four_ways_on_are_offered():
    assert [option.value for option in no_model.options()] == ["free", "key", "local", "look"]


def test_a_free_pick_logs_in_and_the_sentence_goes_on():
    shell = FakeShell("free")
    assert run(shell) is True
    assert shell.logins == [no_model.FREE_PROVIDER]
    assert shell.screen.buffer.text == ""  # Sent, not kept in the box.


def test_a_key_pick_leaves_the_provider_to_the_login():
    shell = FakeShell("key")
    assert run(shell) is True
    assert shell.logins == [""]


def test_the_way_to_a_local_model_keeps_the_sentence_in_the_box():
    shell = FakeShell("local")
    assert run(shell) is False
    assert shell.screen.buffer.text == "what is in this project"


def test_an_escape_keeps_the_sentence():
    shell = FakeShell(None)
    assert run(shell, "hello there") is False
    assert shell.screen.buffer.text == "hello there"


def test_a_refused_key_is_named_in_the_first_line():
    refusals._refused.clear()
    refusals.refuse("anthropic", 401)
    try:
        assert "Anthropic" in no_model.lines()[0]
    finally:
        refusals._refused.clear()


def test_a_sentence_that_needs_no_model_is_not_stopped_for_one(console_shell, monkeypatch):  # noqa: F811
    ran, asked = [], []

    async def action(name, argument, *_args, **_kwargs):
        ran.append(name)

    async def ask(_shell, text):
        asked.append(text)
        return False

    monkeypatch.setattr(console_shell, "_has_usable_model", lambda: False)
    monkeypatch.setattr(console_shell, "_console_action", action)
    monkeypatch.setattr(no_model, "ask", ask)
    asyncio.run(console_shell.handle("stop everything"))
    assert ran == ["stop_all"] and asked == []
    asyncio.run(console_shell.handle("Explain what this project does"))
    assert ran == ["stop_all"] and asked == ["Explain what this project does"]
