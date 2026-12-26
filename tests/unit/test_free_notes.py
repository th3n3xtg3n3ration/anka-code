# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""When free models take over from each other, the user is told once, in one calm line."""

from io import StringIO
from types import SimpleNamespace

import pytest
from rich.console import Console

from anka.cli import language
from anka.cli.acp import EditorEvents
from anka.cli.free_notes import move_line, show_move
from anka.cli.ui.agent_view import AgentView
from anka.gateway import free

BACK = 1_800_000_000.0


def payload(why, back_at=BACK, source="OpenRouter", target="Google Gemini"):
    return free.moved_event(source, target, why, back_at)


@pytest.fixture
def english(monkeypatch):
    monkeypatch.setattr(language._Current, "code", "en")


def test_each_reason_has_its_own_line(english):
    until = free.local_time(BACK)
    assert move_line(payload("day")) == (
        f"OpenRouter's free requests are used up until {until}."
        " Going on with Google Gemini, also free."
    )
    assert move_line(payload("day", back_at=None)) == (
        "OpenRouter's free requests are used up. Going on with Google Gemini, also free."
    )
    assert move_line(payload("minute")).startswith("OpenRouter is busy for a minute.")
    assert move_line(payload("size")).startswith("OpenRouter cannot take this request.")
    assert move_line(payload("refused")).startswith("OpenRouter does not offer this model.")
    for why in ("minute", "size", "refused", "day"):
        assert move_line(payload(why)).endswith("Going on with Google Gemini, also free.")


def test_a_damaged_event_says_nothing(english):
    assert move_line("not json") == ""
    assert move_line("[1, 2]") == ""
    assert move_line('{"from": "A", "to": "B", "why": "unknown-reason"}') == ""


def test_every_language_has_its_own_line(monkeypatch):
    english = {}
    for code in language.LANGUAGES:
        monkeypatch.setattr(language._Current, "code", code)
        english[code] = move_line(payload("minute"))
        assert english[code]
    assert english["en"].startswith("OpenRouter is busy")
    for code, line in english.items():
        if code != "en":
            assert "Google Gemini" in line and "OpenRouter" in line, code
            assert line != english["en"], code


def test_only_a_move_event_is_shown(english):
    shown = []
    assert show_move("free_moved", payload("minute"), shown.append) is True
    assert shown == [move_line(payload("minute"))]
    assert show_move("text", "hello", shown.append) is False
    assert show_move("replaced", "local", shown.append) is False
    assert len(shown) == 1


def test_the_console_shows_the_line_once_per_change(english):
    console = Console(file=StringIO(), width=120)
    view = AgentView(console, SimpleNamespace(waiting=[]))
    view.stream("free_moved", payload("day"))
    text = console.file.getvalue()
    assert "Going on with Google Gemini, also free." in text
    assert "used up until" in text


def test_acp_and_machine_show_the_same_line(english):
    events = EditorEvents.__new__(EditorEvents)
    heard = []
    events.notice = heard.append
    events.stream("free_moved", payload("size"))
    assert heard == [move_line(payload("size"))]


def test_the_turkish_line_is_translated(monkeypatch):
    monkeypatch.setattr(language._Current, "code", "tr")
    assert "ücretsiz istekleri" in move_line(payload("day"))


def test_doctor_says_whether_a_free_source_is_ready(tmp_path, english):
    from anka.cli.credentials import CredentialManager
    from anka.cli.diagnostics import run_checks

    checks = {
        title: (healthy, detail)
        for healthy, title, detail in run_checks(tmp_path, CredentialManager())
    }
    healthy, detail = checks["Free models"]
    assert not healthy and detail == "no free source is ready"
    CredentialManager().set_key("openrouter", "or-test-key")
    free.save_agreed(["openrouter"], free.agreed_path())
    checks = {
        title: (healthy, detail)
        for healthy, title, detail in run_checks(tmp_path, CredentialManager())
    }
    assert checks["Free models"] == (True, "OpenRouter works now")
