# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The chat on the whole screen, with its own scrolling; the plain console stays the default."""

from __future__ import annotations

from typing import Callable, List, Optional

from prompt_toolkit.formatted_text import ANSI


class FullView:
    """Shows the printed lines of the chat, one screen at a time, and scrolls them."""

    def __init__(self, lines: Callable[[], List[str]]) -> None:
        self.lines = lines  # The chat so far, one string for each line.
        self.open = False
        # The first line shown; None follows the newest line, as a console does.
        self.top: Optional[int] = None

    def toggle(self) -> None:
        self.open = not self.open
        self.top = None

    def _first(self, total: int, rows: int) -> int:
        last = max(0, total - max(1, rows))
        return last if self.top is None else min(max(0, self.top), last)

    def text(self, rows: int) -> ANSI:
        lines = self.lines()
        first = self._first(len(lines), rows)
        return ANSI("\n".join(lines[first : first + max(1, rows)]))

    def move(self, delta: int, rows: int) -> None:
        """Scroll by lines; reaching the newest line follows it again."""
        total = len(self.lines())
        rows = max(1, rows)
        if delta == 0:
            return
        moved = self._first(total, rows) + delta
        if moved >= total - rows:
            self.top = None
        else:
            self.top = max(0, moved)
