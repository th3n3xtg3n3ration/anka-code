# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/tidy: a rewrite goes into the box for the user to send; an empty or runaway answer is refused."""

import asyncio
from types import SimpleNamespace

import pytest

from anka.cli import tidy
from anka.cli.shell import AnkaInteractiveShell


def test_a_rewrite_is_the_answer_without_its_spaces():
    assert (
        tidy.cleaned("  Add a total to cart.py.\n", "add total cart") == "Add a total to cart.py."
    )


def test_an_empty_answer_is_refused():
    assert tidy.cleaned("   ", "add total") is None


def test_a_runaway_answer_is_refused():
    assert tidy.cleaned("x" * 5_000, "add total") is None


class Buffer:
    def __init__(self, text):
        self.text = text
        self.cursor_position = 0
        self.saved = 0

    def save_to_undo_stack(self):
        self.saved += 1


class Out:
    def __init__(self):
        self.lines = []

    def print(self, *parts, **_options):
        self.lines.extend(str(part) for part in parts if part)


def shell_with(text, answer, cost=0.01):
    calls = []

    async def execute(request):
        calls.append(request)
        return SimpleNamespace(text=answer, cost_usd=cost, usage=None)

    gateway = SimpleNamespace(execute_request=execute)
    buffer = Buffer(text)
    return (
        SimpleNamespace(
            screen=SimpleNamespace(buffer=buffer),
            gateway=gateway,
            console=Out(),
            _model_name=lambda: "some-model",
            _count=lambda tokens, cost_usd: calls.append(("cost", cost_usd)),
        ),
        buffer,
        calls,
    )


def test_tidy_puts_the_rewrite_in_the_box_and_keeps_the_first_text_one_undo_away(monkeypatch):
    shell, buffer, calls = shell_with("add a total cart pls", "Add a total to cart.py.")
    asyncio.run(AnkaInteractiveShell._command_tidy(shell, ""))
    assert buffer.text == "Add a total to cart.py."
    assert buffer.saved == 1  # The first text went on the undo stack before the rewrite.


def test_tidy_with_an_empty_box_asks_nothing():
    shell, buffer, calls = shell_with("   ", "unused")
    with pytest.raises(RuntimeError):
        asyncio.run(AnkaInteractiveShell._command_tidy(shell, ""))
    assert calls == []


def test_tidy_refuses_a_runaway_answer_and_keeps_the_box():
    shell, buffer, calls = shell_with("add a total", "x" * 9_000)
    with pytest.raises(RuntimeError):
        asyncio.run(AnkaInteractiveShell._command_tidy(shell, ""))
    assert buffer.text == "add a total"


def test_tidy_never_sends_the_rewrite_itself():
    shell, buffer, calls = shell_with("add a total", "Add a total to cart.py.")
    asyncio.run(AnkaInteractiveShell._command_tidy(shell, ""))
    # One model call, and the answer ends in the box: nothing is submitted.
    assert len([c for c in calls if not isinstance(c, tuple)]) == 1
    assert not hasattr(shell, "submitted")
