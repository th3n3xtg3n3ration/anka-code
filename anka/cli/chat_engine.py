"""Conversation rendering for the interactive CLI."""

from __future__ import annotations

import re
from typing import Callable, Optional

from rich.console import Console
from rich.markdown import Markdown
from rich.markup import escape
from rich.status import Status

from anka.cli.credentials import CredentialManager
from anka.conversation import ConversationEngine
from anka.gateway import AIGateway


class ChatEngine:
    """Render model responses without artificial token delays."""

    _LOCAL_GREETING = re.compile(
        r"^\s*(?:selam(?:lar)?|merhaba|hey|hi|hello|naber|nasılsın)"
        r"(?:\s+(?:anka|nasılsın|naber))?[!?.\s]*$",
        re.IGNORECASE,
    )

    def __init__(
        self,
        console: Optional[Console] = None,
        gateway: Optional[AIGateway] = None,
        credential_manager: Optional[CredentialManager] = None,
        on_model_resolved: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.console = console or Console()
        self.on_model_resolved = on_model_resolved
        self.conversation = ConversationEngine(
            credential_manager=credential_manager,
            gateway=gateway,
        )

    async def respond(
        self,
        user_prompt: str,
        model_name: Optional[str] = None,
    ) -> str:
        """Run one persisted conversation turn and render the final response."""
        if self._LOCAL_GREETING.fullmatch(user_prompt):
            response_text = "Selam! Nasıl yardımcı olabilirim?"
            self.console.print(Markdown(response_text))
            return response_text

        model_label = model_name or "automatic"
        response_text = ""

        try:
            with Status(
                f"[dim]Thinking · {escape(model_label)}[/dim]",
                console=self.console,
                spinner="dots",
            ):
                turn = await self.conversation.execute_turn(
                    user_prompt,
                    override_model=model_name,
                )
                response_text = turn.assistant_response
                if self.on_model_resolved is not None and turn.model_name:
                    self.on_model_resolved(turn.model_name)
        except Exception as exc:
            self.console.print(
                f"[bold red]Model request failed[/bold red]\n  [red]{escape(str(exc))}[/red]\n"
            )
            return ""

        self.console.print(Markdown(response_text))
        return response_text
