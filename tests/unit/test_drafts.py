# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Ctrl+S puts a request aside, Up brings back what Ctrl+C or Esc Esc cleared, Esc Esc opens /rewind."""

import asyncio
from io import StringIO

import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.console import Console

from anka.cli.ui import drafts
from anka.cli.ui.composer import ComposerState
from anka.cli.ui.screen import Screen


@pytest.fixture(autouse=True)
def state_folder(tmp_path, monkeypatch):
    folder = tmp_path / "state"
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(folder))
    return folder


def make_screen(project, pipe):
    return Screen(
        ComposerState("w", "main", "m", 5.0),
        project,
        Console(file=StringIO(), width=80, color_system=None),
        arguments={},
        prompt_input=pipe,
        prompt_output=DummyOutput(),
    )


async def _type(pipe, keys):
    pipe.send_text(keys)
    await asyncio.sleep(0.15)


async def _end(pipe, reading):
    pipe.send_text("\x15\x04")  # Empty the box, then Ctrl+D leaves.
    with pytest.raises(EOFError):
        await asyncio.wait_for(reading, timeout=5)


async def test_a_put_aside_request_comes_back_after_a_restart_and_goes_once_sent(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    with create_pipe_input() as pipe:
        screen = make_screen(project, pipe)
        reading = asyncio.ensure_future(screen.read_async())
        await _type(pipe, "fix the parser")
        await _type(pipe, "\x13")  # Ctrl+S
        assert screen.buffer.text == ""
        assert drafts.load(project) == ("fix the parser", [])
        await _end(pipe, reading)

    with create_pipe_input() as pipe:  # The window was closed and Anka started again.
        screen = make_screen(project, pipe)
        sent = []
        screen.on_submit = sent.append
        reading = asyncio.ensure_future(screen.read_async())
        await _type(pipe, "\x13")
        assert screen.buffer.text == "fix the parser"
        await _type(pipe, "\r")
        assert sent == ["fix the parser"]
        assert drafts.load(project) is None
        await _end(pipe, reading)


async def test_a_draft_that_looks_like_a_secret_is_not_kept(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    with create_pipe_input() as pipe:
        screen = make_screen(project, pipe)
        reading = asyncio.ensure_future(screen.read_async())
        await _type(pipe, "use password=hunter2hunter2 now")
        await _type(pipe, "\x13")
        assert screen.buffer.text == "use password=hunter2hunter2 now"  # Still in the box.
        assert drafts.load(project) is None
        await _end(pipe, reading)


async def test_up_brings_back_what_ctrl_c_cleared(tmp_path):
    with create_pipe_input() as pipe:
        screen = make_screen(tmp_path, pipe)
        reading = asyncio.ensure_future(screen.read_async())
        await _type(pipe, "keep me")
        await _type(pipe, "\x03")  # Ctrl+C clears the box
        assert screen.buffer.text == ""
        await _type(pipe, "\x1b[A")
        assert screen.buffer.text == "keep me"
        await _end(pipe, reading)


async def test_escape_twice_clears_the_box_and_twice_in_the_empty_box_opens_rewind(tmp_path):
    with create_pipe_input() as pipe:
        screen = make_screen(tmp_path, pipe)
        sent = []
        screen.on_submit = sent.append
        reading = asyncio.ensure_future(screen.read_async())
        await _type(pipe, "half a thought")
        await _type(pipe, "\x1b")
        await _type(pipe, "\x1b")
        assert screen.buffer.text == "" and sent == []
        await _type(pipe, "\x1b")
        await _type(pipe, "\x1b")
        assert sent == ["/rewind"]
        await _end(pipe, reading)


def test_another_request_leaves_what_was_put_aside(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "home"))
    assert drafts.keep(tmp_path, "first", [])
    assert drafts.keep(tmp_path, "second", [("[pasted text 1: 20 lines]", "long")])
    assert drafts.load(tmp_path) == ("second", [("[pasted text 1: 20 lines]", "long")])
    assert drafts.keep(tmp_path, "second, longer", [], again=True)
    drafts.forget(tmp_path)
    assert drafts.load(tmp_path) == ("first", [])
    drafts.forget(tmp_path)
    assert drafts.load(tmp_path) is None
