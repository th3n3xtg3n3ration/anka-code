# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A newer version is told once for each version, not at each start."""

from anka.cli import update


def test_a_newer_version_is_told_once(tmp_path, monkeypatch):
    monkeypatch.setattr(update, "_state_path", lambda: tmp_path / "update-check.json")
    monkeypatch.setattr(update, "wanted", lambda setting: True)
    monkeypatch.setattr(update, "_remembered", lambda: (0.0, "99.0.0"))
    first = update.notice_once(True)
    assert "99.0.0" in first
    assert update.notice_once(True) == ""  # The second start says nothing.


def test_a_newer_version_is_told_again_when_a_newer_one_comes(tmp_path, monkeypatch):
    monkeypatch.setattr(update, "_state_path", lambda: tmp_path / "update-check.json")
    monkeypatch.setattr(update, "wanted", lambda setting: True)
    monkeypatch.setattr(update, "_remembered", lambda: (0.0, "99.0.0"))
    assert update.notice_once(True)
    monkeypatch.setattr(update, "_remembered", lambda: (0.0, "99.0.1"))
    assert "99.0.1" in update.notice_once(True)


def test_nothing_is_said_when_the_user_turned_the_check_off(tmp_path, monkeypatch):
    monkeypatch.setattr(update, "_state_path", lambda: tmp_path / "update-check.json")
    monkeypatch.setattr(update, "_remembered", lambda: (0.0, "99.0.0"))
    assert update.notice_once(False) == ""
