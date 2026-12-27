# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The key from any app: parsed, checked with a stand-in, stored off by default. No real key is registered."""

from pathlib import Path

import pytest

from anka.desktop import ask, hotkey


class Fake:
    """A stand-in for the system: it says whether the key is free, and records the release."""

    def __init__(self, free=True):
        self.free = free
        self.released = 0
        self.asked = None

    def register(self, combo):
        self.asked = combo
        return self.free

    def release(self):
        self.released += 1


@pytest.fixture(autouse=True)
def no_real_registrar(monkeypatch):
    # Every test uses a stand-in; the real call is never made from the suite.
    monkeypatch.setattr(hotkey, "_system_registrar", lambda: None)


def test_a_combination_is_one_or_more_modifiers_and_one_key():
    assert hotkey.parse("ctrl+alt+a") == hotkey.Combo(("alt", "ctrl"), "a")
    assert hotkey.parse("Cmd+Shift+Space") == hotkey.Combo(("cmd", "shift"), "space")
    assert hotkey.parse("option+k") == hotkey.Combo(("alt",), "k")


@pytest.mark.parametrize("text", ["", "a", "ctrl", "ctrl+a+b", "ctrl+alt+%", "ctrl+ctrl"])
def test_a_key_that_is_not_a_shortcut_is_refused(text):
    with pytest.raises(hotkey.HotkeyError):
        hotkey.parse(text)


def test_the_mac_and_windows_codes_are_the_known_ones():
    assert hotkey.mac_codes(hotkey.parse("ctrl+alt+a")) == (0x00, 0x1000 | 0x800)
    assert hotkey.mac_codes(hotkey.parse("cmd+shift+space")) == (0x31, 0x100 | 0x200)
    assert hotkey.win_codes(hotkey.parse("ctrl+alt+a")) == (ord("A"), 0x2 | 0x1)
    assert hotkey.win_codes(hotkey.parse("cmd+1")) == (ord("1"), 0x8)


def test_a_free_key_is_said_free_and_taken_back_at_once():
    fake = Fake(free=True)
    assert hotkey.check("ctrl+alt+a", registrar=fake) == "free"
    assert fake.released == 1
    assert fake.asked == hotkey.parse("ctrl+alt+a")


def test_a_key_another_app_holds_is_said_taken_and_still_released():
    fake = Fake(free=False)
    assert hotkey.check("ctrl+alt+a", registrar=fake) == "taken"
    assert fake.released == 1


def test_on_linux_the_check_says_unsupported_and_nothing_is_registered(monkeypatch):
    monkeypatch.setattr(hotkey, "_system_registrar", lambda: None)
    assert hotkey.check("ctrl+alt+a") == "unsupported"


def test_the_key_is_off_by_default_and_a_saved_key_is_normalised(tmp_path):
    assert hotkey.saved(tmp_path) == ""  # Off: nothing is registered.
    hotkey.save("ctrl+alt+a", tmp_path)
    assert hotkey.saved(tmp_path) == "alt+ctrl+a"
    hotkey.save("off", tmp_path)
    assert hotkey.saved(tmp_path) == ""


def test_a_broken_key_file_is_off(tmp_path):
    (tmp_path / hotkey.FILE).write_text("not json", encoding="utf-8")
    assert hotkey.saved(tmp_path) == ""


def test_the_ask_page_shows_the_project_name_escaped_and_no_script_from_it(tmp_path):
    page = ask.page(tmp_path / "<b>mine")  # Not made: Windows takes no such name.
    assert "&lt;b&gt;mine" in page
    assert "<b>mine" not in page
    assert "pywebview.api.send" in page


def test_what_the_window_sends_is_queued_in_the_project_for_approval(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    project = tmp_path / "proj"
    project.mkdir()
    task = ask.AskApi(project).send("  fix the parser  ")
    from anka.kernel.store import TaskStore

    record = TaskStore().get(task)
    assert Path(record.workspace).resolve() == project.resolve()
    assert record.approval_mode == "Safe"
    assert record.description == "fix the parser"


def test_an_empty_or_too_long_request_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    with pytest.raises(ValueError):
        ask.queue("   ", tmp_path)
    with pytest.raises(ValueError):
        ask.queue("x" * (ask.MAX_TEXT + 1), tmp_path)


def test_the_last_project_is_the_newest_task_and_none_without_tasks(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    assert ask.last_project() is None
    first, second = tmp_path / "a", tmp_path / "b"
    first.mkdir()
    second.mkdir()
    ask.queue("one", first)
    ask.queue("two", second)
    assert ask.last_project() == second


def _cli(*args):
    from typer.testing import CliRunner

    from anka.cli.main import app

    return CliRunner().invoke(app, ["desktop", *args])


def test_a_free_key_is_saved_and_the_command_says_it_is_not_from_other_apps_yet(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(hotkey, "_system_registrar", lambda: Fake(free=True))
    result = _cli("--key", "ctrl+alt+a")
    assert result.exit_code == 0
    assert hotkey.saved() == "alt+ctrl+a"
    assert "not opened from other apps by this version yet" in result.output


def test_a_taken_key_is_said_and_not_saved(monkeypatch, tmp_path):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(hotkey, "_system_registrar", lambda: Fake(free=False))
    result = _cli("--key", "ctrl+alt+a")
    assert result.exit_code == 1
    assert "Another app holds that key" in result.output
    assert hotkey.saved() == ""


def test_on_linux_the_command_says_how_to_bind_it(monkeypatch, tmp_path):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(hotkey, "_system_registrar", lambda: None)
    result = _cli("--key", "ctrl+alt+a")
    assert result.exit_code == 0
    assert "bind the command anka desktop --ask" in result.output
    assert hotkey.saved() == ""


def test_off_turns_the_key_off(monkeypatch, tmp_path):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    hotkey.save("ctrl+alt+a")
    assert _cli("--key", "off").exit_code == 0
    assert hotkey.saved() == ""


def test_a_key_that_is_not_a_shortcut_is_refused_without_a_check(monkeypatch, tmp_path):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(hotkey, "_system_registrar", lambda: Fake(free=True))
    result = _cli("--key", "a")
    assert result.exit_code != 0
    assert hotkey.saved() == ""
