# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The window's quiet line about a newer version: shown until the user says Later."""

import io

from rich.console import Console

from anka.cli import update


def _state(monkeypatch, tmp_path, latest, told=""):
    path = tmp_path / "update-check.json"
    monkeypatch.setattr(update, "_state_path", lambda: path)
    monkeypatch.setattr(update, "wanted", lambda setting: setting)
    import json

    state = {"asked": str(10**9), "latest": latest}
    if told:
        state["told"] = told
    path.write_text(json.dumps(state), encoding="utf-8")
    return path


def test_the_line_shows_a_newer_version_until_later(monkeypatch, tmp_path):
    _state(monkeypatch, tmp_path, "9.9.9")
    assert update.window_line(True) == "9.9.9"
    update.later()
    assert update.window_line(True) == ""


def test_a_version_that_is_not_newer_gives_no_line(monkeypatch, tmp_path):
    _state(monkeypatch, tmp_path, "0.0.1")
    assert update.window_line(True) == ""


def test_a_newer_version_after_later_shows_again(monkeypatch, tmp_path):
    _state(monkeypatch, tmp_path, "9.9.9", told="9.9.9")
    assert update.window_line(True) == ""
    _state(monkeypatch, tmp_path, "9.9.10")
    assert update.window_line(True) == "9.9.10"


def test_the_setting_off_gives_no_line(monkeypatch, tmp_path):
    _state(monkeypatch, tmp_path, "9.9.9")
    assert update.window_line(False) == ""


def test_a_successful_update_refreshes_the_entry_and_a_failed_one_does_not(monkeypatch):
    monkeypatch.setattr(
        update,
        "find_installation",
        lambda: update.Installation("uv", ("uv", "tool", "upgrade", "anka-code"), runs=True),
    )
    refreshed = []
    console = Console(file=io.StringIO(), width=100)
    update.update(
        console,
        run=lambda command, **kw: type("Done", (), {"returncode": 0})(),
        installed_version=lambda: "0.40.0",
        refresh_entry=lambda: refreshed.append(True),
    )
    assert refreshed == [True]
    update.update(
        console,
        run=lambda command, **kw: type("Done", (), {"returncode": 1})(),
        installed_version=lambda: "0.39.0",
        refresh_entry=lambda: refreshed.append(True),
    )
    assert refreshed == [True]
