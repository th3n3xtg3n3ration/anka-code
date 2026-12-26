# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
""" "No, and say why": the reason is typed in the box and goes on to the model; the work goes on."""

import asyncio
from io import StringIO

import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.console import Console

from anka.agent.events import Decision
from anka.agent.tools import _declined
from anka.cli.ui.composer import ComposerState
from anka.cli.ui.screen import Screen
from anka.cli.ui.select import Option


def make_screen(tmp_path, pipe):
    return Screen(
        ComposerState("w", "main", "m", 5.0),
        tmp_path,
        Console(file=StringIO(), width=80, color_system=None),
        arguments={},
        prompt_input=pipe,
        prompt_output=DummyOutput(),
    )


def test_a_refusal_with_a_reason_is_not_a_declined_turn():
    outcome = _declined(reason="not this file, use the other one")
    assert not outcome.declined and outcome.failed
    assert "not this file, use the other one" in outcome.content
    assert _declined().declined


def test_a_decision_has_no_reason_unless_one_was_given():
    assert Decision(False).reason == ""
    assert Decision(False, reason="later").reason == "later"


async def test_the_reason_is_typed_in_the_box_and_returned(tmp_path):
    with create_pipe_input() as pipe:
        screen = make_screen(tmp_path, pipe)
        reading = asyncio.ensure_future(screen.read_async())
        asking = asyncio.ensure_future(screen.ask_reason("Why not?"))
        await asyncio.sleep(0.1)
        pipe.send_text("use the\nother file\r")
        assert await asyncio.wait_for(asking, timeout=5) == "use the other file"
        assert screen.buffer.text == ""
        pipe.send_text("\x04")
        with pytest.raises(EOFError):
            await asyncio.wait_for(reading, timeout=5)


async def test_escape_while_asked_gives_no_reason(tmp_path):
    with create_pipe_input() as pipe:
        screen = make_screen(tmp_path, pipe)
        reading = asyncio.ensure_future(screen.read_async())
        asking = asyncio.ensure_future(screen.ask_reason("Why not?"))
        await asyncio.sleep(0.1)
        pipe.send_text("\x1b")
        await asyncio.sleep(0.1)
        assert await asyncio.wait_for(asking, timeout=5) == ""
        pipe.send_text("\x04")
        with pytest.raises(EOFError):
            await asyncio.wait_for(reading, timeout=5)


async def test_the_w_key_answers_no_and_say_why(tmp_path):
    with create_pipe_input() as pipe:
        screen = make_screen(tmp_path, pipe)
        options = [
            Option("yes", "Yes", key="y"),
            Option("no", "No", key="n"),
            Option("why", "No, and say why", key="w"),
        ]
        asking = asyncio.ensure_future(screen.choose_async("Run this?", options))
        await asyncio.sleep(0.1)
        pipe.send_text("w")
        assert await asyncio.wait_for(asking, timeout=5) == "why"
