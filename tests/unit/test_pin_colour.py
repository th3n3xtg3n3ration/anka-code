# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Pins with a colour: one word from the list, kept with the pin; anything else is refused."""

import pytest

from anka.conversation.session import PIN_COLOURS, SessionManager


def manager(tmp_path):
    return SessionManager(tmp_path / "sessions")


def test_a_pin_keeps_its_colour(tmp_path):
    sessions = manager(tmp_path)
    sessions.pin("session-a", colour="red")
    assert sessions.pinned_ids() == ["session-a"]
    assert sessions.pin_colour("session-a") == "red"


def test_a_pin_without_colour_has_none(tmp_path):
    sessions = manager(tmp_path)
    sessions.pin("session-a")
    assert sessions.pin_colour("session-a") == ""


def test_unpinning_removes_the_colour(tmp_path):
    sessions = manager(tmp_path)
    sessions.pin("session-a", colour="blue")
    sessions.pin("session-a", on=False)
    assert sessions.pinned_ids() == [] and sessions.pin_colour("session-a") == ""


def test_an_unknown_colour_is_refused_and_nothing_is_written(tmp_path):
    sessions = manager(tmp_path)
    with pytest.raises(ValueError):
        sessions.pin("session-a", colour="rainbow")
    assert sessions.pinned_ids() == []


def test_a_colour_written_by_hand_outside_the_list_is_read_as_none(tmp_path):
    sessions = manager(tmp_path)
    sessions.pin("session-a")
    (tmp_path / "sessions" / "session-a.pin").write_text("pinned \x1b[31mred", encoding="utf-8")
    assert sessions.pin_colour("session-a") == ""
    assert sessions.pinned_ids() == ["session-a"]


def test_the_list_of_colours_is_fixed():
    assert "red" in PIN_COLOURS and "" not in PIN_COLOURS
