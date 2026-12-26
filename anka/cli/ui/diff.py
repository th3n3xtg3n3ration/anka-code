# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Unified diffs of proposed changes."""

from __future__ import annotations

import difflib
import re
from typing import Any, List, Tuple

from rich.cells import chop_cells
from rich.console import Console
from rich.text import Text

from anka.cli.language import t
from anka.cli.ui.palette import LOOK
from anka.cli.ui.style import pad, printable

LINE_STYLES = {"+": "#c8f7d0 on #12301b", "-": "#ffd0d0 on #3a1618"}
HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def diff_lines(patch: Any) -> List[str]:
    """Return the unified diff of one patch without file headers."""
    before = getattr(patch, "original", "").splitlines()
    after = getattr(patch, "content", "").splitlines()
    return list(difflib.unified_diff(before, after, lineterm="", n=2))[2:]


def diff_stats(patch: Any) -> Tuple[int, int]:
    """Return the number of added and removed lines."""
    lines = diff_lines(patch)
    return (
        sum(line.startswith("+") for line in lines),
        sum(line.startswith("-") for line in lines),
    )


def render_diff_lines(console: Console, lines: List[str], limit: int = 0) -> None:
    """Print numbered diff lines literally; model output must not be read as markup."""
    shown = lines[:limit] if limit else lines
    # Leave the last column free: some terminals wrap a line that fills it.
    width = max(20, console.width - 10)
    old = new = 0
    for line in shown:
        hunk = HUNK.match(line)
        if hunk:
            if (old, new) != (0, 0):
                console.print(Text("      ⋮", style=LOOK.faint))
            old, new = int(hunk.group(1)), int(hunk.group(2))
            continue
        mark = line[:1]
        number = old if mark == "-" else new
        old += mark != "+"
        new += mark != "-"
        text = printable(line).expandtabs(4)
        style = LINE_STYLES.get(mark, LOOK.muted)
        # Long lines are folded rather than cut: a reviewer must see all of them.
        for place, part in enumerate(chop_cells(text, width) or [""]):
            row = Text(f"  {number if place == 0 else '':>5} ", style=LOOK.faint)
            row.append(pad(part, width) if mark in LINE_STYLES else part, style=style)
            console.print(row, no_wrap=True, overflow="ignore", crop=False)
    if len(shown) < len(lines):
        console.print(
            Text(
                "      " + t("… {count} more lines", count=len(lines) - len(shown)),
                style=LOOK.muted,
            )
        )
