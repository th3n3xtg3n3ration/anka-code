"""Full review of proposed changes for the CLI."""

from __future__ import annotations

from typing import Any, List, Optional

from rich.console import Console
from rich.markup import escape

from anka.cli.ui.diff import diff_lines, render_diff_lines


class ExplainRenderer:
    """Show the purpose and the complete diff of every file."""

    def __init__(self, console: Optional[Console] = None) -> None:
        self.console = console or Console()

    def render_explanation(self, patches: List[Any]) -> None:
        for patch in patches:
            path = escape(getattr(patch, "file_path", ""))
            description = escape(getattr(patch, "description", "") or "No description")
            self.console.print(f"[bold]{path}[/bold] [dim]{description}[/dim]")
            render_diff_lines(self.console, diff_lines(patch))
            self.console.print()
