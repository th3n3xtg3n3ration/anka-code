"""
Compact File Result Renderer for Anka AIOS CLI
"""

from __future__ import annotations

from typing import List, Dict, Any, Optional
from rich.console import Console


class ResultRenderer:
    """Renders compact checkmark file results matching Claude Code standard."""

    def __init__(self, console: Optional[Console] = None) -> None:
        self.console = console or Console()

    def render_file_result(self, file_path: str, is_directory: bool = False, file_size_str: Optional[str] = None, mode: str = "normal") -> None:
        """Render single file creation result checkmark."""
        rel_name = file_path.split("/")[-1] if "/" in file_path else file_path
        if is_directory:
            self.console.print(f"  [bold green]✔[/bold green] [bold white]{file_path}/[/bold white]")
        else:
            if mode in ("developer", "debug") and file_size_str:
                self.console.print(f"  [bold green]✔[/bold green] [bold white]{rel_name:<20}[/bold white] [dim]({file_size_str})[/dim]")
            else:
                self.console.print(f"  [bold green]✔[/bold green] [bold white]{rel_name}[/bold white]")
