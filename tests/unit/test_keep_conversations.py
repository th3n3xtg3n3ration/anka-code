# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Old conversations are removed only after the user's word; pinned ones stay (retention, pin)."""

import os
import time

import pytest

from anka.cli.config.manager import PERSONAL_SETTINGS
from anka.conversation import retention
from anka.conversation.session import ConversationSession, ConversationTurn, SessionManager

DAY = 86_400


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "state"))
    return tmp_path / "state"


def make(manager, name, age_days):
    session = ConversationSession(session_id=name)
    session.turns.append(
        ConversationTurn(turn_id="1", user_prompt="hello", assistant_response="hi")
    )
    manager.save_session(session)
    old = time.time() - age_days * DAY
    os.utime(manager.storage_dir / f"{name}.json", (old, old))
    return name


def remaining(manager):
    return sorted(path.stem for path in manager.storage_dir.glob("session-*.json"))


def test_the_setting_is_only_read_from_the_users_own_file():
    assert "keep_conversations_days" in PERSONAL_SETTINGS


def test_zero_keeps_everything(state):
    manager = SessionManager()
    make(manager, "session-old000", 400)
    assert retention.keep_old(manager, 0, ask=lambda count: True) == []
    assert remaining(manager) == ["session-old000"]


def test_a_changed_setting_asks_how_many_and_a_yes_removes_them(state):
    manager = SessionManager()
    make(manager, "session-old001", 90)
    make(manager, "session-new001", 2)
    asked = []

    def yes(count):
        asked.append(count)
        return True

    assert retention.keep_old(manager, 30, yes) == ["session-old001"]
    assert asked == [1]
    assert remaining(manager) == ["session-new001"]


def test_a_no_keeps_them_and_the_question_comes_again_at_the_next_start(state):
    manager = SessionManager()
    make(manager, "session-old002", 90)
    assert retention.keep_old(manager, 30, lambda count: False) == []
    assert remaining(manager) == ["session-old002"]
    asked = []
    assert retention.keep_old(manager, 30, lambda count: asked.append(count) or True) == [
        "session-old002"
    ]
    assert asked == [1]


def test_without_anyone_to_ask_nothing_is_removed_and_the_question_stays(state):
    manager = SessionManager()
    make(manager, "session-old003", 90)
    assert retention.keep_old(manager, 30, None) == []
    assert retention.keep_old(manager, 30, lambda count: True) == ["session-old003"]


def test_after_a_yes_newer_stale_ones_go_without_asking(state):
    manager = SessionManager()
    make(manager, "session-old004", 90)
    retention.keep_old(manager, 30, lambda count: True)
    make(manager, "session-old005", 60)
    asked = []
    assert retention.keep_old(manager, 30, lambda count: asked.append(count) or True) == [
        "session-old005"
    ]
    assert asked == []


def test_a_pinned_conversation_stays_and_the_active_one_stays(state):
    manager = SessionManager()
    make(manager, "session-pin001", 400)
    make(manager, "session-open01", 400)
    make(manager, "session-gone01", 400)
    manager.pin("session-pin001")
    manager.get_or_create_session("session-open01")
    assert retention.keep_old(manager, 30, lambda count: True) == ["session-gone01"]
    assert remaining(manager) == ["session-open01", "session-pin001"]


def test_pin_and_unpin_and_removal_of_a_conversation(state):
    manager = SessionManager()
    make(manager, "session-pin002", 1)
    manager.pin("session-pin002")
    assert manager.pinned_ids() == ["session-pin002"]
    manager.pin("session-pin002", on=False)
    assert manager.pinned_ids() == []
    manager.pin("session-pin002")
    manager.remove("session-pin002")
    assert manager.pinned_ids() == []
    assert not list(manager.storage_dir.glob("session-pin002*"))


def test_a_zero_setting_forgets_the_answer_so_a_later_setting_asks_again(state):
    manager = SessionManager()
    make(manager, "session-old006", 90)
    retention.keep_old(manager, 30, lambda count: False)
    retention.keep_old(manager, 0, None)
    asked = []
    assert retention.keep_old(manager, 30, lambda count: asked.append(count) or True) == [
        "session-old006"
    ]
    assert asked == [1]
    assert remaining(manager) == []
