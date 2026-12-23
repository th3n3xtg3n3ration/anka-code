"""
Minimalist Approval UI for Anka AIOS CLI
"""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable, List, Optional

from rich.console import Console

from anka.cli.ui.explain import ExplainRenderer


class ApprovalManager:
    """Handles minimal borderless interactive approval UI matching Claude Code standard."""

    def __init__(
        self,
        console: Optional[Console] = None,
        input_reader: Optional[Callable[[str], Awaitable[str]]] = None,
    ) -> None:
        self.console = console or Console()
        self.input_reader = input_reader
        self.explain_renderer = ExplainRenderer(self.console)

    async def _read_choice(self, prompt: str) -> str:
        if self.input_reader is not None:
            value = await self.input_reader(prompt)
        else:
            value = await asyncio.to_thread(input, prompt)
        return value.strip().lower()

    async def prompt_approval(
        self,
        patches: List[Any],
        approval_mode: str = "Safe",
    ) -> bool:
        """Prompt user for approval with support for [Y], [N], and [E] Explain."""
        if approval_mode.lower() in ("autonomous", "unrestricted"):
            return True

        count = len(patches)
        noun = "change" if count == 1 else "changes"
        self.console.print(f"Apply {count} proposed {noun}?")
        self.console.print(
            "  [bold cyan]Y[/bold cyan] Apply   "
            "[bold cyan]N[/bold cyan] Cancel   "
            "[bold cyan]E[/bold cyan] Review full diff"
        )
        user_choice = await self._read_choice("Choose [y/N/e]: ")

        if user_choice in ("e", "explain"):
            self.console.print()
            self.explain_renderer.render_explanation(patches)
            self.console.print(f"Apply {count} proposed {noun}?")
            self.console.print("  [bold cyan]Y[/bold cyan] Apply   [bold cyan]N[/bold cyan] Cancel")
            user_choice = await self._read_choice("Choose [y/N]: ")

        return user_choice in ("y", "yes")
