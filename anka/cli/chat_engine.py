"""Conversation rendering for the interactive CLI."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from rich.console import Console
from rich.markdown import Markdown
from rich.markup import escape
from rich.status import Status

from anka.cli.credentials import CredentialManager
from anka.conversation import ConversationEngine, ConversationTurn
from anka.conversation.tools import WorkspaceTools
from anka.gateway import AIGateway


class ChatEngine:
    """Render model responses and the project tools used to reach them."""

    _TURKISH_GREETING = re.compile(
        r"^\s*(?:selam(?:lar)?|merhaba|hey|naber|nasılsın)(?:\s+(?:anka|nasılsın|naber))?[!?.\s]*$",
        re.IGNORECASE,
    )
    _ENGLISH_GREETING = re.compile(r"^\s*(?:hi|hello)(?:\s+anka)?[!?.\s]*$", re.IGNORECASE)

    def __init__(
        self,
        console: Optional[Console] = None,
        gateway: Optional[AIGateway] = None,
        credential_manager: Optional[CredentialManager] = None,
        root_path: Optional[Path] = None,
        on_turn: Optional[Callable[[ConversationTurn], None]] = None,
    ) -> None:
        self.console = console or Console()
        self.on_turn = on_turn
        self.conversation = ConversationEngine(
            credential_manager=credential_manager,
            gateway=gateway,
            tools=WorkspaceTools(root_path) if root_path is not None else None,
            on_tool=self._show_tool,
        )

    async def respond(self, user_prompt: str, model_name: Optional[str] = None) -> str:
        """Run one persisted conversation turn and render the final response."""
        greeting = self._local_greeting(user_prompt)
        if greeting:
            self.console.print(Markdown(greeting))
            return greeting

        try:
            with Status(
                f"[dim]Thinking · {escape(model_name or 'automatic')}[/dim]",
                console=self.console,
                spinner="dots",
            ):
                turn = await self.conversation.execute_turn(user_prompt, override_model=model_name)
        except Exception as exc:
            self.console.print(f"[red]✗ {escape(str(exc))}[/red]")
            return ""

        if self.on_turn is not None:
            self.on_turn(turn)
        self.console.print(Markdown(turn.assistant_response))
        return turn.assistant_response

    def _local_greeting(self, prompt: str) -> str:
        if self._TURKISH_GREETING.fullmatch(prompt):
            return "Selam! Nasıl yardımcı olabilirim?"
        if self._ENGLISH_GREETING.fullmatch(prompt):
            return "Hello! How can I help?"
        return ""

    def _show_tool(self, name: str, args: Dict[str, Any]) -> None:
        detail = " ".join(str(value) for value in args.values())[:80]
        self.console.print(f"[dim]  ⤷ {escape(name)} {escape(detail)}[/dim]")
