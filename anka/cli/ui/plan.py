"""Proposed-change summary for the CLI."""

from __future__ import annotations

from typing import Any, List, Optional

from rich.console import Console
from rich.markup import escape

from anka.cli.ui.diff import diff_lines, diff_stats, render_diff_lines
from anka.cli.ui.palette import LOOK

LABELS = {"CREATE_DIR": "Create directory", "CREATE_FILE": "Create", "PATCH_FILE": "Update"}
PREVIEW_LINES = 30


class PlanRenderer:
    """Show which files change and how."""

    def __init__(self, console: Optional[Console] = None) -> None:
        self.console = console or Console()

    def render_plan(self, patches: List[Any], preview: bool = False) -> None:
        """List the files, optionally with a bounded diff of each."""
        for patch in patches:
            action = getattr(patch, "action_type", "CREATE_FILE")
            path = escape(getattr(patch, "file_path", ""))
            label = LABELS.get(action, "Change")
            mark = f"[{LOOK.accent}]●[/{LOOK.accent}]"
            if action == "CREATE_DIR":
                self.console.print(f"{mark} {label} [bold]{path}/[/bold]", highlight=False)
                continue
            added, removed = diff_stats(patch)
            counts = f"[{LOOK.good}]+{added}[/{LOOK.good}]"
            if removed:
                counts += f" [{LOOK.bad}]-{removed}[/{LOOK.bad}]"
            self.console.print(f"{mark} {label} [bold]{path}[/bold]  {counts}", highlight=False)
            if preview:
                render_diff_lines(self.console, diff_lines(patch), PREVIEW_LINES)
        self.console.print()
