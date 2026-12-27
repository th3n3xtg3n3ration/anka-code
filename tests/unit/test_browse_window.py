# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The window's side of the browser watch: steps, pictures and pause, read from the conversation's folder."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest

from anka.agent.browse_record import PAUSE, Gate, StepRecorder
from anka.desktop.api import Api

PNG = b"\x89PNG\r\n\x1a\n" + b"p" * 30
SID = "session-abc12345"


@pytest.fixture(autouse=True)
def config_home(tmp_path: Path, monkeypatch) -> Path:
    home = tmp_path / "config"
    home.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    return home


def _record(config_home: Path, count: int) -> None:
    recorder = StepRecorder(config_home / "sessions" / f"{SID}.browse")
    for number in range(count):
        recorder.add("click", f"https://example.org/{number}?t=1", f"step {number}", PNG)


def test_the_window_lists_the_steps_after_a_number_and_says_if_paused(config_home: Path):
    _record(config_home, 4)
    answer = Api().call("browse_steps", {"session": SID, "after": 2})
    assert answer["ok"] and answer["paused"] is False
    assert [s["n"] for s in answer["steps"]] == [3, 4]
    assert answer["steps"][0]["address"] == "https://example.org/2"  # Never the query.


def test_a_picture_comes_back_as_base64_and_an_unknown_number_as_nothing(config_home: Path):
    _record(config_home, 1)
    api = Api()
    picture = api.call("browse_picture", {"session": SID, "n": 1})
    assert base64.b64decode(picture["data"]) == PNG
    assert api.call("browse_picture", {"session": SID, "n": 9})["data"] == ""


def test_pause_is_a_flag_the_engine_reads(config_home: Path):
    _record(config_home, 1)
    folder = config_home / "sessions" / f"{SID}.browse"
    api = Api()
    assert api.call("browse_pause", {"session": SID, "on": True})["paused"] is True
    assert api.call("browse_steps", {"session": SID})["paused"] is True
    assert Gate(folder).paused  # The engine's gate sees what the window wrote.
    api.call("browse_pause", {"session": SID, "on": False})
    assert not (folder / PAUSE).exists()
    assert api.call("browse_steps", {"session": SID})["paused"] is False


@pytest.mark.parametrize("bad", ["../etc", "session-abc/../x", "", "a b", "session-" + "x" * 300])
def test_a_name_that_is_not_a_conversation_is_refused(bad: str):
    answer = Api().call("browse_steps", {"session": bad})
    assert answer["ok"] is False


def test_a_bad_number_reads_as_the_first_step(config_home: Path):
    _record(config_home, 2)
    answer = Api().call("browse_steps", {"session": SID, "after": "x"})
    assert [s["n"] for s in answer["steps"]] == [1, 2]


class _Window:
    """A stand-in for the visible window: records its command and never opens anything."""

    def __init__(self):
        self.commands = []
        self.pid = 4242

    def __call__(self, command):
        self.commands.append(command)
        return self

    def poll(self):
        return 0  # Already ended: giving back needs to end nothing.


class _SignInWindow:
    """A stand-in for a secure site's window (sign_in.open_window): it records the browser and address."""

    def __init__(self):
        self.commands = []

    def __call__(self, browser, url, **kwargs):
        self.commands.append([browser, url])
        return _Closable()


class _Closable:
    def cookies(self):
        return []

    def close(self):
        pass


def _takeover_setup(config_home: Path, monkeypatch, paused: bool, address: str | None):
    from anka.agent import takeover
    from anka.agent.browse_record import set_paused

    window = _SignInWindow()
    monkeypatch.setattr(takeover.sign_in, "open_window", window)
    monkeypatch.setattr(takeover, "launch", _Window())
    monkeypatch.setattr("anka.desktop.api.find_browser", lambda *a, **k: "/stand-in/browser")
    folder = config_home / "sessions" / f"{SID}.browse"
    _record(config_home, 1)
    if paused:
        set_paused(folder, True)
    if address:
        takeover.set_where(folder, address)
    return window, folder


def test_take_over_opens_a_visible_window_of_anka_with_its_own_profile(
    config_home: Path, monkeypatch
):
    window, folder = _takeover_setup(
        config_home, monkeypatch, True, "https://shop.example.org/cart"
    )
    answer = Api().call("browse_takeover", {"session": SID, "on": True})
    assert answer["ok"] and answer["taken"] is True
    (command,) = window.commands
    assert command[1] == "https://shop.example.org/cart"  # The address the step was at.
    assert str(config_home) not in str(command)  # Its own profile, never the user's.
    assert Api().call("browse_steps", {"session": SID})["taken"] is True


def test_give_back_clears_the_flag_and_the_window_is_not_opened_twice(
    config_home: Path, monkeypatch
):
    window, folder = _takeover_setup(config_home, monkeypatch, True, "https://example.org/a")
    Api().call("browse_takeover", {"session": SID, "on": True})
    assert Api().call("browse_takeover", {"session": SID, "on": False})["taken"] is False
    assert Api().call("browse_steps", {"session": SID})["taken"] is False
    assert len(window.commands) == 1


def test_a_page_that_is_not_paused_cannot_be_taken_over(config_home: Path, monkeypatch):
    window, _ = _takeover_setup(config_home, monkeypatch, False, "https://example.org/a")
    answer = Api().call("browse_takeover", {"session": SID, "on": True})
    assert answer["reason"] == "not_paused" and window.commands == []


def test_a_paused_page_without_an_address_says_so(config_home: Path, monkeypatch):
    window, _ = _takeover_setup(config_home, monkeypatch, True, None)
    answer = Api().call("browse_takeover", {"session": SID, "on": True})
    assert answer["reason"] == "no_address" and window.commands == []


def test_a_file_address_is_never_handed_to_a_window(config_home: Path, monkeypatch):
    window, _ = _takeover_setup(config_home, monkeypatch, True, "file:///Users/someone/secret.txt")
    answer = Api().call("browse_takeover", {"session": SID, "on": True})
    assert answer["taken"] is False and window.commands == []


def test_refresh_keeps_the_flag_fresh_and_opens_nothing(config_home: Path, monkeypatch):
    window, folder = _takeover_setup(config_home, monkeypatch, True, "https://example.org/a")
    Api().call("browse_takeover", {"session": SID, "on": True})
    assert (
        Api().call("browse_takeover", {"session": SID, "on": True, "refresh": True})["taken"]
        is True
    )
    assert len(window.commands) == 1
