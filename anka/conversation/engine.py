"""
Anka Conversation Engine - UI-Agnostic Core SDK Engine
"""

from __future__ import annotations

import uuid
import asyncio
from typing import AsyncGenerator, Dict, List, Optional, Any
from dataclasses import dataclass

from anka.conversation.session import SessionManager, ConversationSession, ConversationTurn
from anka.gateway import AIGateway, GatewayRequest, GatewayResponse
from anka.cli.credentials import CredentialManager


@dataclass
class TurnStreamChunk:
    """A streaming text chunk produced during turn processing."""

    text_delta: str
    turn_id: str
    is_final: bool = False


class ConversationEngine:
    """UI-Agnostic Conversation Engine SDK.

    Coordinates session management, multi-turn history, AI Gateway invocation,
    and structured streaming. Completely independent of any CLI/TUI/REST presentation framework.
    """

    def __init__(
        self,
        credential_manager: Optional[CredentialManager] = None,
        gateway: Optional[AIGateway] = None,
        session_manager: Optional[SessionManager] = None,
    ) -> None:
        self.cred_mgr = credential_manager or CredentialManager()
        self.gateway = gateway or AIGateway(credential_manager=self.cred_mgr)
        self.session_mgr = session_manager or SessionManager()

    def _resolve_model(self) -> str:
        creds = self.cred_mgr.load_credentials()
        if creds.openrouter_api_key:
            return "openrouter/auto"
        elif creds.anthropic_api_key:
            return "claude-3-5-sonnet"
        elif creds.openai_api_key:
            return "gpt-4o"
        elif creds.deepseek_api_key:
            return "deepseek-v3"
        return "llama3.3:70b"

    async def execute_turn(
        self,
        user_prompt: str,
        session_id: Optional[str] = None,
        override_model: Optional[str] = None,
    ) -> AsyncGenerator[TurnStreamChunk, None]:
        """Execute a single conversation turn and yield streaming text chunks."""
        session = self.session_mgr.get_or_create_session(session_id)
        model_name = override_model or self._resolve_model()
        turn_id = f"turn-{uuid.uuid4().hex[:8]}"

        # Construct prompt with conversation history
        history_msgs = session.build_history_messages(max_turns=6)
        formatted_history = ""
        for m in history_msgs:
            formatted_history += f"{m.role.value.capitalize()}: {m.content}\n"

        full_prompt = (
            f"{session.system_prompt}\n\n"
            f"Conversation History:\n{formatted_history}\n"
            f"User Prompt: {user_prompt}"
        )

        req = GatewayRequest(
            prompt=full_prompt,
            model_name=model_name,
            max_tokens=2048,
            temperature=0.2,
        )

        accumulated_text = ""
        try:
            resp = await self.gateway.execute_request(req)
            accumulated_text = resp.text
            yield TurnStreamChunk(text_delta=accumulated_text, turn_id=turn_id, is_final=True)

            # Record turn in session history
            turn = ConversationTurn(
                turn_id=turn_id,
                user_prompt=user_prompt,
                assistant_response=accumulated_text,
                intent_group="CHAT",
                tokens_used=resp.prompt_tokens + resp.completion_tokens,
                cost_usd=resp.cost_usd,
            )
            session.add_turn(turn)
            self.session_mgr.save_session(session)

        except Exception as e:
            err_text = f"❌ Error in ConversationEngine: {str(e)}"
            yield TurnStreamChunk(text_delta=err_text, turn_id=turn_id, is_final=True)
