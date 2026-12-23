"""Suggest how to run a newly created program."""

from __future__ import annotations

import shlex
from pathlib import Path
from typing import Any, Dict, List, Optional

from rich.console import Console
from rich.markup import escape

ENTRY_POINTS = ("main.py", "app.py", "server.py", "index.html")


class RunGuidanceRenderer:
    """Name the entry point; never claim that something is already running."""

    def __init__(self, console: Optional[Console] = None) -> None:
        self.console = console or Console()
        # The console runs a command when it starts with "!".
        self.command_prefix = ""

    def render_guidance(self, written_files: List[Dict[str, Any]]) -> None:
        """Print one next step when a new program has an obvious entry point."""
        created = [Path(item["path"]) for item in written_files if item.get("created", True)]
        entry = next(
            (path for name in ENTRY_POINTS for path in created if path.name == name),
            created[0] if len(created) == 1 and created[0].suffix == ".py" else None,
        )
        if entry is None or "tests" in entry.parts or entry.name.startswith("test_"):
            return
        target = shlex.quote(entry.as_posix())
        command = f"open {target}" if entry.suffix == ".html" else f"python3 {target}"
        self.console.print(
            f"  [dim]Next step[/dim]  {self.command_prefix}{escape(command)}", highlight=False
        )
