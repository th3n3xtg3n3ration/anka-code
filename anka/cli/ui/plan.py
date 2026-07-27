"""
Minimalist Plan Renderer for Anka AIOS CLI
"""

from __future__ import annotations

from typing import List, Any, Optional
from rich.console import Console


class PlanRenderer:
    """Renders minimalist un-bordered plan lists matching Claude Code standard."""

    def __init__(self, console: Optional[Console] = None) -> None:
        self.console = console or Console()

    def render_plan(self, patches: List[Any]) -> None:
        """Render borderless plan bullet list."""
        self.console.print("[bold cyan]Plan[/bold cyan]")
        for patch in patches:
            action = getattr(patch, "action_type", "CREATE_FILE")
            file_path = getattr(patch, "file_path", "")
            
            if action == "CREATE_DIR":
                self.console.print(f"  • Create [bold white]{file_path}/[/bold white]")
            else:
                rel_name = file_path.split("/")[-1] if "/" in file_path else file_path
                self.console.print(f"  • Add [bold white]{rel_name}[/bold white]")
        self.console.print("  • Run tests\n")
