# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The box with vim keys when the setting asks for them; Ctrl+Z suspends Anka."""

import asyncio
import os
from io import StringIO

import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.console import Console

from anka.cli.config.manager import PERSONAL_SETTINGS, AnkaCLIConfig
from anka.cli.ui.composer import ComposerState, TerminalComposer


def make_composer(tmp_path, pipe, vim=False):
    return TerminalComposer(
        ComposerState("w", "main", "m", 5.0),
        tmp_path,
        Console(file=StringIO(), width=100, color_system=None),
        prompt_input=pipe,
        prompt_output=DummyOutput(),
        vim=vim,
    )


def test_the_editing_setting_is_normal_unless_chosen_and_is_personal():
    assert AnkaCLIConfig().editing == "normal"
    assert "editing" in PERSONAL_SETTINGS


async def test_vim_keys_work_and_the_box_says_which_mode_it_is_in(tmp_path):
    with create_pipe_input() as pipe:
        composer = make_composer(tmp_path, pipe, vim=True)
        reading = asyncio.ensure_future(composer.read_async())
        await asyncio.sleep(0.1)
        pipe.send_text("abc")
        await asyncio.sleep(0.1)
        assert "INSERT" in "".join(text for _style, text in composer._status_line())
        pipe.send_text("\x1b")
        await asyncio.sleep(1.6)  # A lone Escape waits for a moment, then means normal mode.
        assert "NORMAL" in "".join(text for _style, text in composer._status_line())
        pipe.send_text("x")
        await asyncio.sleep(0.1)
        assert composer.buffer.text == "ab"
        pipe.send_text("\r")
        assert await asyncio.wait_for(reading, timeout=5) == "ab"


async def test_without_the_setting_keys_insert_as_always(tmp_path):
    with create_pipe_input() as pipe:
        composer = make_composer(tmp_path, pipe)
        reading = asyncio.ensure_future(composer.read_async())
        await asyncio.sleep(0.1)
        pipe.send_text("abc")
        await asyncio.sleep(0.1)
        assert "INSERT" not in "".join(text for _style, text in composer._status_line())
        assert composer.buffer.text == "abc"
        pipe.send_text("\x15\x04")
        with pytest.raises(EOFError):
            await asyncio.wait_for(reading, timeout=5)


@pytest.mark.skipif(os.name != "posix", reason="Ctrl+Z suspends on macOS and Linux only")
async def test_ctrl_z_suspends_and_the_box_is_drawn_again(tmp_path):
    with create_pipe_input() as pipe:
        composer = make_composer(tmp_path, pipe)
        suspended = []
        composer.app.suspend_to_background = lambda *_args, **_kw: suspended.append(True)
        reading = asyncio.ensure_future(composer.read_async())
        await asyncio.sleep(0.1)
        pipe.send_text("\x1a")
        await asyncio.sleep(0.1)
        assert suspended == [True]
        pipe.send_text("\x04")
        with pytest.raises(EOFError):
            await asyncio.wait_for(reading, timeout=5)


async def test_a_command_typed_right_after_escape_keeps_its_slash(tmp_path):
    with create_pipe_input() as pipe:
        composer = make_composer(tmp_path, pipe)
        reading = asyncio.ensure_future(composer.read_async())
        await asyncio.sleep(0.1)
        pipe.send_text("\x1b")
        await asyncio.sleep(0.15)  # Longer than a key sequence of the terminal takes.
        pipe.send_text("/plan\r")
        assert await asyncio.wait_for(reading, timeout=5) == "/plan"
