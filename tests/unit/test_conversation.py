# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Conversation session and history tests."""

import tempfile
from pathlib import Path

import pytest

from anka.conversation import (
    ConversationSession,
    ConversationTurn,
    SessionManager,
)


def test_session_manager_crud():
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        sm = SessionManager(storage_dir=tmp_path)

        session = sm.get_or_create_session("test-session-1")
        assert session.session_id == "test-session-1"

        turn = ConversationTurn(
            turn_id="turn-1",
            user_prompt="Hello Anka",
            assistant_response="Hello developer!",
            tokens_used=100,
            cost_usd=0.001,
        )
        session.add_turn(turn)
        sm.save_session(session)

        # Reload session from disk
        sm_reloaded = SessionManager(storage_dir=tmp_path)
        reloaded = sm_reloaded.get_or_create_session("test-session-1")
        assert len(reloaded.turns) == 1
        assert reloaded.turns[0].user_prompt == "Hello Anka"
        assert reloaded.total_tokens == 100


def test_session_manager_rejects_path_traversal(tmp_path):
    manager = SessionManager(storage_dir=tmp_path)
    with pytest.raises(ValueError, match="Invalid session_id"):
        manager.get_or_create_session("../../escape")

    assert not (tmp_path.parent / "escape.json").exists()


def test_conversation_history_uses_assistant_role():
    session = ConversationSession(session_id="safe-session")
    session.add_turn(
        ConversationTurn(
            turn_id="turn-1",
            user_prompt="Hello",
            assistant_response="Hi",
        )
    )

    history = session.build_history_messages()

    assert history[0].role.value == "user"
    assert history[1].role.value == "assistant"
