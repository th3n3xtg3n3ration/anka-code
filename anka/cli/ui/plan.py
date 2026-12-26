# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Summary and full diff of proposed changes."""

from __future__ import annotations

from typing import List, Optional

from rich.console import Console
from rich.text import Text

from anka.cli.language import t
from anka.cli.ui.diff import diff_lines, diff_stats, render_diff_lines
from anka.cli.ui.palette import LOOK
from anka.cli.ui.style import printable
from anka.execution.changes import FileChange


class PlanRenderer:
    """Show which files change and how."""

    def __init__(self, console: Optional[Console] = None) -> None:
        self.console = console or Console()

    def render_plan(self, changes: List[FileChange], preview: bool = False) -> None:
        """List the files, optionally with the complete diff of each."""
        for change in changes:
            line = Text.assemble(
                ("● ", LOOK.accent), (t(change.verb), "bold"), f" {printable(change.path)}  "
            )
            if change.is_binary:
                line.append(t("binary file"), style=LOOK.muted)
            else:
                added, removed = diff_stats(change)
                line.append(f"+{added}", style=LOOK.good)
                if removed:
                    line.append(f" -{removed}", style=LOOK.bad)
            self.console.print(line, highlight=False)
            if preview and not change.is_binary:
                render_diff_lines(self.console, diff_lines(change))
        self.console.print()
