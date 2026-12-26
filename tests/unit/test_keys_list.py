# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
""" "?" in the empty box lists the keys; the key that closes the list is not lost."""

import asyncio
from io import StringIO

from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.console import Console

from anka.cli.commands import KEYS
from anka.cli.ui.composer import ComposerState, TerminalComposer


def make_composer(tmp_path, pipe):
    return TerminalComposer(
        ComposerState("w", "main", "m", 5.0),
        tmp_path,
        Console(file=StringIO(), width=80, color_system=None),
        prompt_input=pipe,
        prompt_output=DummyOutput(),
    )


async def test_question_mark_lists_the_keys_and_the_next_key_is_kept(tmp_path):
    with create_pipe_input() as pipe:
        composer = make_composer(tmp_path, pipe)
        reading = asyncio.ensure_future(composer.read_async())
        await asyncio.sleep(0.1)
        pipe.send_text("?")
        await asyncio.sleep(0.1)
        assert composer.keys_open and composer.buffer.text == ""
        assert any("Ctrl+O" in key for key, _meaning in KEYS)
        pipe.send_text("x")
        await asyncio.sleep(0.1)
        assert not composer.keys_open
        assert composer.buffer.text == "x"
        pipe.send_text("\r")
        assert await asyncio.wait_for(reading, timeout=5) == "x"


async def test_question_mark_in_a_written_request_is_a_question_mark(tmp_path):
    with create_pipe_input() as pipe:
        composer = make_composer(tmp_path, pipe)
        reading = asyncio.ensure_future(composer.read_async())
        await asyncio.sleep(0.1)
        pipe.send_text("why?")
        await asyncio.sleep(0.1)
        assert not composer.keys_open and composer.buffer.text == "why?"
        pipe.send_text("\r")
        assert await asyncio.wait_for(reading, timeout=5) == "why?"
