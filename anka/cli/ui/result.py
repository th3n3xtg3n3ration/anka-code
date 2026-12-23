"""One line per written file."""

from __future__ import annotations

from typing import Optional

from rich.console import Console
from rich.markup import escape

from anka.cli.ui.palette import LOOK


class ResultRenderer:
    """Confirm what was written."""

    def __init__(self, console: Optional[Console] = None) -> None:
        self.console = console or Console()

    def render_file_result(
        self,
        file_path: str,
        is_directory: bool = False,
        action_type: str = "CREATE_FILE",
    ) -> None:
        verb = "Updated" if action_type == "PATCH_FILE" else "Created"
        name = escape(file_path) + ("/" if is_directory else "")
        self.console.print(
            f"[{LOOK.good}]✓[/{LOOK.good}] {verb} [bold]{name}[/bold]", highlight=False
        )
