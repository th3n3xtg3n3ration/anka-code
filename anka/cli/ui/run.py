# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Suggest how to run a newly created program."""

from __future__ import annotations

import shlex
from pathlib import Path
from typing import List, Optional

from rich.console import Console
from rich.markup import escape

from anka.execution.changes import FileChange

ENTRY_POINTS = ("main.py", "app.py", "server.py", "index.html")


class RunGuidanceRenderer:
    """Name the entry point; never claim that something is already running."""

    def __init__(self, console: Optional[Console] = None) -> None:
        self.console = console or Console()

    def render_guidance(self, changes: List[FileChange]) -> None:
        """Print one next step when a new program has an obvious entry point."""
        created = [Path(change.path) for change in changes if change.before is None]
        entry = next(
            (path for name in ENTRY_POINTS for path in created if path.name == name),
            created[0] if len(created) == 1 and created[0].suffix == ".py" else None,
        )
        if entry is None or "tests" in entry.parts or entry.name.startswith("test_"):
            return
        target = shlex.quote(entry.as_posix())
        command = f"open {target}" if entry.suffix == ".html" else f"python3 {target}"
        self.console.print(f"  [dim]Next step[/dim]  {escape(command)}", highlight=False)
