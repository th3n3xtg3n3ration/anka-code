# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/resume: pinned conversations keep the order the user puts them in; an unread mark for new turns."""

from anka.conversation.session import ConversationSession, ConversationTurn, SessionManager


def make(tmp_path):
    return SessionManager(tmp_path / "sessions")


def add_pins(manager, *ids):
    for session_id in ids:
        manager.pin(session_id, on=True, colour="red")


def test_a_new_pin_goes_last_and_moving_swaps_places(tmp_path):
    manager = make(tmp_path)
    add_pins(manager, "session-a", "session-b", "session-c")
    assert manager.pinned_ids() == ["session-a", "session-b", "session-c"]
    assert manager.move_pin("session-c", -1) is True
    assert manager.pinned_ids() == ["session-a", "session-c", "session-b"]


def test_the_first_cannot_move_up_nor_the_last_down(tmp_path):
    manager = make(tmp_path)
    add_pins(manager, "session-a", "session-b")
    assert manager.move_pin("session-a", -1) is False
    assert manager.move_pin("session-b", 1) is False
    assert manager.move_pin("session-z", -1) is False  # Not pinned at all.


def test_moving_keeps_the_colour(tmp_path):
    manager = make(tmp_path)
    add_pins(manager, "session-a", "session-b")
    manager.move_pin("session-b", -1)
    assert manager.pin_colour("session-b") == "red"


def test_repinning_keeps_the_place(tmp_path):
    manager = make(tmp_path)
    add_pins(manager, "session-a", "session-b")
    manager.move_pin("session-b", -1)
    manager.pin("session-b", on=True, colour="blue")
    assert manager.pinned_ids() == ["session-b", "session-a"]


def conversation(session_id, stamp):
    session = ConversationSession(session_id=session_id)
    session.turns.append(ConversationTurn("t", "hi", "hello", timestamp=stamp))
    return session


def test_a_turn_added_after_the_last_look_is_unread(tmp_path):
    manager = make(tmp_path)
    session = conversation("session-a", "2026-12-26T10:00:00+00:00")
    manager.mark_seen("session-a", "2026-12-26T10:00:00+00:00")
    assert manager.is_unread(session) is False
    session.turns.append(
        ConversationTurn("t2", "more", "done", timestamp="2026-12-26T11:00:00+00:00")
    )
    assert manager.is_unread(session) is True


def test_a_conversation_never_marked_is_not_shown_as_new(tmp_path):
    manager = make(tmp_path)
    assert manager.is_unread(conversation("session-q", "2026-12-26T10:00:00+00:00")) is False


def test_an_empty_conversation_is_never_unread(tmp_path):
    manager = make(tmp_path)
    assert manager.is_unread(ConversationSession(session_id="session-e")) is False
