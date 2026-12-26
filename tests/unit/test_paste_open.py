# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tab on the label of a long paste shows its text again, to be read or changed."""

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


async def test_tab_on_a_long_paste_label_shows_its_text_again(tmp_path):
    lines = "".join(f"line {number}\r" for number in range(1, 14))
    with create_pipe_input() as pipe:
        screen = make_screen(tmp_path, pipe)
        sent = []
        screen.on_submit = sent.append
        reading = asyncio.ensure_future(screen.read_async())
        await asyncio.sleep(0.1)
        pipe.send_text(f"\x1b[200~{lines}\x1b[201~")
        await asyncio.sleep(0.2)
        assert screen.buffer.text.startswith("[pasted text 1:")
        pipe.send_text("\t")
        await asyncio.sleep(0.1)
        assert screen.buffer.text.startswith("line 1\nline 2")
        assert screen._pastes == []
        pipe.send_text("\r")
        await asyncio.sleep(0.1)
        assert sent == ["\n".join(f"line {number}" for number in range(1, 14))]
        pipe.send_text("\x04")
        with pytest.raises(EOFError):
            await asyncio.wait_for(reading, timeout=5)
