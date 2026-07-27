"""
Minimalist Approval UI for Anka AIOS CLI
"""

from __future__ import annotations

from typing import List, Any, Optional
from rich.console import Console
from anka.cli.ui.explain import ExplainRenderer


class ApprovalManager:
    """Handles minimal borderless interactive approval UI matching Claude Code standard."""

    def __init__(self, console: Optional[Console] = None) -> None:
        self.console = console or Console()
        self.explain_renderer = ExplainRenderer(self.console)

    def prompt_approval(self, patches: List[Any], approval_mode: str = "Safe") -> bool:
        """Prompt user for approval with support for [Y], [N], and [E] Explain."""
        if approval_mode.lower() in ("autonomous", "unrestricted"):
            return True

        count = len(patches)
        noun = "change" if count == 1 else "changes"
        self.console.print(f"Apply {count} proposed {noun}?")
        user_choice = input(
            "[Y] Apply    [N] Cancel    [E] Review details\n\nAnka > "
        ).strip().lower()

        if user_choice in ("e", "explain"):
            self.explain_renderer.render_explanation(patches)
            self.console.print(f"Apply {count} proposed {noun}?")
            user_choice = input("[Y] Apply    [N] Cancel\n\nAnka > ").strip().lower()

        return user_choice in ("y", "yes")
