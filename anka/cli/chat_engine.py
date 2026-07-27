"""Conversation rendering for the interactive CLI."""

from __future__ import annotations

from typing import Optional

from rich.console import Console
from rich.markdown import Markdown
from rich.markup import escape
from rich.status import Status

from anka.cli.credentials import CredentialManager
from anka.conversation import ConversationEngine
from anka.gateway import AIGateway


class ChatEngine:
    """Render model responses without artificial token delays."""

    def __init__(
        self,
        console: Optional[Console] = None,
        gateway: Optional[AIGateway] = None,
        credential_manager: Optional[CredentialManager] = None,
    ) -> None:
        self.console = console or Console()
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
        except Exception as exc:
            self.console.print(
                f"[bold red]Model request failed[/bold red]\n  [red]{escape(str(exc))}[/red]\n"
            )
            return ""

        self.console.print(Markdown(response_text))
        return response_text
