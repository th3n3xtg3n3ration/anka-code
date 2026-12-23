"""Unified diffs of proposed changes."""

from __future__ import annotations

import difflib
from typing import Any, List, Tuple

from rich.console import Console
from rich.text import Text

STYLES = {"+": "green", "-": "red", "@": "cyan"}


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
    """Print diff lines literally; model output must not be read as markup."""
    shown = lines[:limit] if limit else lines
    for line in shown:
        printable = "".join(char if char.isprintable() or char == "\t" else "�" for char in line)
        console.print(Text(f"    {printable}", style=STYLES.get(line[:1], "dim")))
    if len(shown) < len(lines):
        console.print(Text(f"    … {len(lines) - len(shown)} more lines (E shows all)", "dim"))
