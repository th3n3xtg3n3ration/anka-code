"""
Compact File Result Renderer for Anka AIOS CLI
"""

from __future__ import annotations

from typing import Optional

from rich.console import Console


class ResultRenderer:
    """Renders compact checkmark file results matching Claude Code standard."""

    def __init__(self, console: Optional[Console] = None) -> None:
        self.console = console or Console()

    def render_file_result(
        self,
        file_path: str,
        is_directory: bool = False,
        file_size_str: Optional[str] = None,
        mode: str = "normal",
        action_type: str = "CREATE_FILE",
    ) -> None:
        """Render single file creation result checkmark."""
        if is_directory:
            self.console.print(
                f"  [green]✓[/green] Created directory [bold white]{file_path}/[/bold white]"
            )
        else:
            verb = "Updated" if action_type == "PATCH_FILE" else "Created"
            if mode in ("developer", "debug") and file_size_str:
                self.console.print(
                    f"  [green]✓[/green] {verb} [bold white]{file_path}[/bold white] "
                    f"[dim]({file_size_str})[/dim]"
                )
            else:
                self.console.print(
                    f"  [green]✓[/green] {verb} [bold white]{file_path}[/bold white]"
                )
