# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The up arrow in an empty box takes the last queued request back for editing."""

import asyncio
from io import StringIO

import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.console import Console

from anka.cli.ui.composer import ComposerState
from anka.cli.ui.screen import Screen


def make_screen(tmp_path, pipe):
    return Screen(
        ComposerState("w", "main", "m", 5.0),
        tmp_path,
        Console(file=StringIO(), width=80, color_system=None),
        arguments={},
        prompt_input=pipe,
        prompt_output=DummyOutput(),
    )


async def test_up_takes_the_last_queued_request_back_and_enter_sends_it(tmp_path):
    with create_pipe_input() as pipe:
        screen = make_screen(tmp_path, pipe)
        screen.later = ["first", "second"]
        screen.waiting = []
        sent = []
        screen.on_submit = sent.append
        reading = asyncio.ensure_future(screen.read_async())
        await asyncio.sleep(0.1)
        pipe.send_text("\x1b[A")
        await asyncio.sleep(0.1)
        assert screen.buffer.text == "second"
        assert screen.later == ["first"] and screen.withdrawn == ["second"]
        pipe.send_text("!\r")
        await asyncio.sleep(0.1)
        assert sent == ["second!"]
        pipe.send_text("\x04")
        with pytest.raises(EOFError):
            await asyncio.wait_for(reading, timeout=5)


async def test_up_without_a_queue_keeps_the_history(tmp_path):
    with create_pipe_input() as pipe:
        screen = make_screen(tmp_path, pipe)
        assert not screen.take_back()
        reading = asyncio.ensure_future(screen.read_async())
        await asyncio.sleep(0.1)
        pipe.send_text("\x1b[A")
        await asyncio.sleep(0.1)
        assert screen.buffer.text == ""
        pipe.send_text("\x04")
        with pytest.raises(EOFError):
            await asyncio.wait_for(reading, timeout=5)


def test_a_request_typed_while_the_agent_works_comes_back_too(tmp_path):
    with create_pipe_input() as pipe:
        screen = make_screen(tmp_path, pipe)
        screen.waiting = ["also this"]
        assert screen.take_back()
        assert screen.buffer.text == "also this"
        assert screen.waiting == [] and screen.withdrawn == []
