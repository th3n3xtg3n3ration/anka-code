"""
Unit Tests for anka/conversation (Milestone 3)
"""

import pytest
import tempfile
from pathlib import Path

from anka.conversation import SessionManager, ConversationSession, ConversationTurn, ConversationEngine
from anka.gateway import GatewayResponse


class StubGateway:
    async def execute_request(self, request):
        return GatewayResponse(
            text="Python is a programming language.",
            model_name=request.model_name,
            prompt_tokens=4,
            completion_tokens=6,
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


@pytest.mark.asyncio
async def test_conversation_engine_turn_execution():
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        sm = SessionManager(storage_dir=tmp_path)
        engine = ConversationEngine(session_manager=sm, gateway=StubGateway())

        chunks = []
        async for chunk in engine.execute_turn(
            "What is Python?",
            session_id="test-session-engine",
            override_model="stub-model",
        ):
            chunks.append(chunk.text_delta)

        assert len(chunks) > 0
        assert len("".join(chunks)) > 0

        # Verify turn was recorded
        sess = sm.get_or_create_session("test-session-engine")
        assert len(sess.turns) == 1
