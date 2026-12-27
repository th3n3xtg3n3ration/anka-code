# ruff: noqa: F811
# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Moods that events choose: off by default; with moods on, done, mended and night, one line each."""

import time
from io import StringIO
from types import SimpleNamespace

import pytest
from rich.console import Console

from anka.cli.ui import mascot
from anka.cli.ui.agent_view import AgentView
from anka.cli.ui.composer import ComposerState
from anka.cli.ui.palette import LOOK
from anka.execution.validation import ValidationReport, ValidationStatus
from tests.unit.test_console import console_shell  # noqa: F401


@pytest.fixture(autouse=True)
def look(monkeypatch, tmp_path):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    LOOK.reset()
    yield
    LOOK.reset()


def _view():
    stream = StringIO()
    console = Console(file=stream, width=100, color_system=None)
    screen = SimpleNamespace(state=ComposerState("shop", "main", "m", 5.0), rows=lambda: 40)
    return AgentView(console, screen), stream


def _report(status):
    return ValidationReport(status, "", ["pytest"])


def test_no_event_shows_when_moods_are_off():
    view, stream = _view()
    view.end()
    assert "Done." not in stream.getvalue()
    assert view.current_mood(time.monotonic()) != "done"


def test_a_finished_request_shows_done_with_one_line_when_moods_are_on():
    LOOK.moods = True
    view, stream = _view()
    view.end()
    assert stream.getvalue().count("Done.") == 1
    assert view.current_mood(time.monotonic()) == "done"


def test_a_failed_check_that_passes_again_shows_mended():
    LOOK.moods = True
    view, stream = _view()
    view.tests(_report(ValidationStatus.FAILED), 0)
    assert "Mended" not in stream.getvalue()
    view.tests(_report(ValidationStatus.PASSED), 1)
    assert "Mended: the check passes again." in stream.getvalue()
    assert view.current_mood(time.monotonic()) == "mended"


def test_night_by_the_clock_only_with_moods_on():
    assert mascot.idle_mood(23) == "idle"  # Moods off by default.
    LOOK.moods = True
    assert mascot.idle_mood(23) == "night"
    assert mascot.idle_mood(3) == "night"
    assert mascot.idle_mood(12) == "idle"


async def test_mascot_moods_on_and_off_through_the_console(console_shell):
    await console_shell._command_theme("moods on")
    assert LOOK.moods is True
    assert "Moods are on" in console_shell.console.file.getvalue()
    await console_shell._command_theme("moods off")
    assert LOOK.moods is False


async def test_mascot_moods_setting_is_kept_for_the_next_start(console_shell):
    await console_shell._command_theme("moods on")
    LOOK.reset()
    LOOK.load()
    assert LOOK.moods is True
