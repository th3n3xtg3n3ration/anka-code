# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A conversation that another running console or window has open is not forgotten."""

import subprocess
import sys

import pytest

from anka.conversation.forget import Open, forget
from anka.conversation.session import ConversationSession, ConversationTurn, SessionManager


@pytest.fixture
def manager(tmp_path):
    return SessionManager(tmp_path / "sessions")


def saved(manager, session_id="session-held01"):
    session = ConversationSession(session_id=session_id)
    session.turns.append(
        ConversationTurn(turn_id="1", user_prompt="hi", assistant_response="hello")
    )
    manager.save_session(session)
    return session_id


def test_a_conversation_another_running_process_has_open_is_refused_and_kept(manager):
    session_id = saved(manager)
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        (manager.storage_dir / f"{session_id}.open").write_text(str(other.pid), encoding="utf-8")
        assert manager.open_elsewhere(session_id) is True
        with pytest.raises(Open):
            forget(manager, session_id)
        assert (manager.storage_dir / f"{session_id}.json").is_file()
    finally:
        other.kill()
        other.wait()
    # The process has ended: its mark no longer blocks.
    assert manager.open_elsewhere(session_id) is False
    forget(manager, session_id)
    assert not (manager.storage_dir / f"{session_id}.json").exists()


def test_this_process_its_own_mark_and_a_damaged_mark_do_not_block(manager):
    session_id = saved(manager)
    manager.mark_open(session_id)
    assert manager.open_elsewhere(session_id) is False
    forget(manager, session_id)  # Removes the mark too.
    assert not (manager.storage_dir / f"{session_id}.open").exists()
    manager.mark_open("session-next01")  # Another conversation: the first is not open now.
    session_id = saved(manager, "session-held02")
    (manager.storage_dir / f"{session_id}.open").write_text("not a number", encoding="utf-8")
    assert manager.open_elsewhere(session_id) is False
    forget(manager, session_id)
