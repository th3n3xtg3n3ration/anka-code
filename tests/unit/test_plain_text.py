# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""plain_text for screen readers: no colour codes are written, the live line is still, off by default."""

import io

import pytest
from rich.text import Text

from anka.cli.config.manager import AnkaCLIConfig
from anka.cli.settings import HARMLESS
from anka.cli.ui.style import make_console


def printed(plain):
    out = io.StringIO()
    console = make_console(out, plain=plain)
    console.print(Text("Done.", style="bold red"))
    return out.getvalue()


@pytest.fixture
def colour_terminal(monkeypatch):
    """A terminal that has colours, so that the plain mode has something to remove."""
    monkeypatch.setenv("FORCE_COLOR", "1")
    monkeypatch.delenv("NO_COLOR", raising=False)


def test_plain_text_writes_no_colour_codes(colour_terminal):
    assert "\x1b[" in printed(plain=False)  # The same text in colour, for comparison.
    assert "\x1b[" not in printed(plain=True)
    assert "Done." in printed(plain=True)


def test_plain_text_is_off_by_default_and_is_a_harmless_setting():
    assert AnkaCLIConfig().plain_text is False
    assert "plain_text" in HARMLESS


def test_the_console_without_a_file_has_no_colour_in_plain_mode(colour_terminal):
    assert make_console().color_system is not None
    assert make_console(plain=True).color_system is None


def test_a_still_screen_shows_one_mark_while_working(tmp_path):
    from io import StringIO

    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput
    from rich.console import Console

    from anka.cli.ui.composer import ComposerState
    from anka.cli.ui.screen import Screen

    with create_pipe_input() as pipe:
        screen = Screen(
            ComposerState("w", "main", "m", 5.0),
            tmp_path,
            Console(file=StringIO(), width=80, color_system=None),
            arguments={},
            prompt_input=pipe,
            prompt_output=DummyOutput(),
        )
        screen.busy = True
        screen.still = True
        first_marks = ["".join(part for _style, part in screen._title_line())[:2] for _ in range(3)]
        assert first_marks == ["… ", "… ", "… "]  # One mark, never turning.
        screen.still = False
        marks = "".join(part for _style, part in screen._title_line())
        assert marks[:1] in "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
