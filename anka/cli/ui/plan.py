"""
Minimalist Plan Renderer for Anka AIOS CLI
"""

from __future__ import annotations

from typing import Any, List, Optional

from rich.console import Console


class PlanRenderer:
    """Renders minimalist un-bordered plan lists matching Claude Code standard."""

    def __init__(self, console: Optional[Console] = None) -> None:
        self.console = console or Console()

    def render_plan(self, patches: List[Any]) -> None:
        """Render borderless plan bullet list."""
        self.console.print("[bold cyan]Proposed changes[/bold cyan]")
        for patch in patches:
            action = getattr(patch, "action_type", "CREATE_FILE")
            file_path = getattr(patch, "file_path", "")
            labels = {
                "CREATE_DIR": "Create directory",
                "CREATE_FILE": "Create",
                "PATCH_FILE": "Update",
            }
            label = labels.get(action, "Change")
            suffix = "/" if action == "CREATE_DIR" else ""
            self.console.print(
                f"  [dim]•[/dim] {label} [bold white]{file_path}{suffix}[/bold white]"
            )
        self.console.print()
