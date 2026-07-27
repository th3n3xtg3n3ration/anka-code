"""
Anka Conversation Engine - UI-Agnostic Core SDK Engine
"""

from __future__ import annotations

import uuid
from typing import Optional

from anka.cli.credentials import CredentialManager
from anka.conversation.session import ConversationTurn, SessionManager
from anka.gateway import AIGateway, GatewayRequest


class ConversationEngine:
    """UI-Agnostic Conversation Engine SDK.

    Coordinates session management, multi-turn history, AI Gateway invocation,
    and durable turn persistence independently from CLI or API presentation.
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
            return "openrouter/free"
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
    ) -> ConversationTurn:
        """Execute, persist, and return one conversation turn."""
        session = self.session_mgr.get_or_create_session(session_id)
        model_name = override_model or self._resolve_model()
        turn_id = f"turn-{uuid.uuid4().hex[:8]}"

        # Keep chat requests lean. Coding tasks have a separate context-rich path.
        history_msgs = session.build_history_messages(max_turns=6)
        formatted_history = "\n".join(
            f"{message.role.value.capitalize()}: {message.content}" for message in history_msgs
        )
        formatted_history = formatted_history[-12_000:]
        prompt_parts = []
        if formatted_history:
            prompt_parts.append(f"Conversation history:\n{formatted_history}")
        prompt_parts.append(f"User: {user_prompt}")

        req = GatewayRequest(
            prompt="\n\n".join(prompt_parts),
            system_prompt=session.system_prompt,
            model_name=model_name,
            max_tokens=512,
            temperature=0.2,
            timeout_seconds=25.0,
            max_attempts=1,
            allow_fallbacks=False,
        )

        try:
            resp = await self.gateway.execute_request(req)
            turn = ConversationTurn(
                turn_id=turn_id,
                user_prompt=user_prompt,
                assistant_response=resp.text,
                model_name=resp.model_name,
                intent_group="CHAT",
                tokens_used=resp.prompt_tokens + resp.completion_tokens,
                cost_usd=resp.cost_usd,
            )
            session.model_name = resp.model_name
            session.add_turn(turn)
            self.session_mgr.save_session(session)
            return turn

        except Exception as exc:
            raise RuntimeError(f"Conversation request failed: {exc}") from exc
