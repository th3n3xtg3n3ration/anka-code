"""
Concise Architectural Explain Renderer for Anka AIOS CLI
"""

from __future__ import annotations

from typing import Any, List, Optional

from rich.console import Console


class ExplainRenderer:
    """Renders concise 'Why these files?' explanations matching Claude Code UX."""

    def __init__(self, console: Optional[Console] = None) -> None:
        self.console = console or Console()

    def render_explanation(self, patches: List[Any]) -> None:
        """Render concise per-file explanation."""
        self.console.print("\n[bold cyan]Why these files?[/bold cyan]")
        for patch in patches:
            action = getattr(patch, "action_type", "CREATE_FILE")
            file_path = getattr(patch, "file_path", "")
            desc = getattr(patch, "description", "") or "Source module."
            rel_name = file_path.split("/")[-1] if "/" in file_path else file_path

            if action == "CREATE_DIR":
                self.console.print(f"  [bold white]{file_path}/[/bold white]")
                self.console.print("  Target workspace directory.\n")
            else:
                self.console.print(f"  [bold white]{rel_name}[/bold white]")
                self.console.print(f"  {desc.capitalize()}.\n")
