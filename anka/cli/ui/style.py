# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Colors and small layout helpers shared by everything the console prints."""

from __future__ import annotations

import re
from typing import Any, Dict, List

from rich.cells import cell_len, set_cell_size
from rich.console import Console, ConsoleOptions, RenderResult
from rich.markdown import CodeBlock, Heading, Markdown
from rich.segment import Segment
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text
from rich.theme import Theme, ThemeStackError

from anka.cli.ui.palette import LOOK


def printable(text: str) -> str:
    """Replace control characters, so model output cannot drive the terminal."""
    return "".join(char if char.isprintable() or char in "\t\n" else "�" for char in text)


def gutter(content: Any, mark: str = " ", style: str = "") -> Table:
    """Indent content by two columns with a mark in front of its first line."""
    table = Table.grid(padding=(0, 1, 0, 0))
    table.add_column(width=1)
    table.add_column(ratio=1)
    table.add_row(Text(mark, style=style or LOOK.accent), content)
    return table


def duration(seconds: float) -> str:
    """Format elapsed time the way people read it."""
    if seconds < 60:
        return f"{seconds:.1f}s"
    return f"{int(seconds // 60)}m {int(seconds % 60):02d}s"


def seconds_text(seconds: float) -> str:
    """Time that is still running: whole seconds, so that the line does not flicker."""
    return duration(seconds) if seconds >= 60 else f"{int(seconds)}s"


def make_console(file: Any = None) -> Console:
    """Create the console with Anka's colors behind the usual style names.

    With ``file`` the console keeps the terminal's colors but never moves the
    cursor, so that it can print above a prompt that is being drawn.
    """
    options: Dict[str, Any] = {}
    if file is not None:
        colors = Console().color_system
        options = {"file": file, "force_terminal": False, "color_system": colors}
    return Console(
        **options,
        emoji=False,  # "model:free: busy" is no picture.
        theme=_theme(),
    )


def _theme() -> Theme:
    return Theme(
        {
            # Explicit gray: many terminals ignore the "dim" attribute.
            "dim": LOOK.muted,
            "green": LOOK.good,
            "red": LOOK.bad,
            "yellow": LOOK.warn,
            "cyan": LOOK.accent,
            "markdown.code": LOOK.code,
            "markdown.link": f"underline {LOOK.accent}",
            "markdown.link_url": f"underline {LOOK.accent}",
            "markdown.item.bullet": LOOK.accent,
            "markdown.item.number": LOOK.accent,
        }
    )


def apply_look(console: Console) -> None:
    """Give a console the colors in use now."""
    try:
        console.pop_theme()
    except ThemeStackError:
        pass  # Nothing was changed yet.
    console.push_theme(_theme())


class _PlainCode(CodeBlock):
    """Code without the blank lines and background Rich adds."""

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        yield Syntax(
            str(self.text).rstrip(),
            self.lexer_name,
            theme=self.theme,
            word_wrap=True,
            padding=(0, 2),
            background_color="default",
        )


class _PlainHeading(Heading):
    """Left-aligned headings; Rich centers them inside a box by default."""

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        self.text.justify = "left"
        self.text.stylize(f"bold {LOOK.accent}" if self.tag in {"h1", "h2"} else "bold")
        yield self.text


class AnswerMarkdown(Markdown):
    """Markdown as Anka prints it."""

    elements = {
        **Markdown.elements,
        "heading_open": _PlainHeading,
        "fence": _PlainCode,
        "code_block": _PlainCode,
    }

    def __init__(self, text: str) -> None:
        super().__init__(printable(text), code_theme="ansi_dark")

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        # Rich starts lists with a blank line; the caller decides about spacing.
        segments: List[Segment] = []
        for item in super().__rich_console__(console, options):
            if isinstance(item, Segment):
                segments.append(item)
            else:
                segments.extend(console.render(item, options))
        lines = list(Segment.split_lines(segments))
        while lines and not "".join(segment.text for segment in lines[0]).strip():
            lines.pop(0)
        while lines and not "".join(segment.text for segment in lines[-1]).strip():
            lines.pop()
        for line in lines:
            yield from line
            yield Segment.line()


FENCE = re.compile(r"^\s*(```|~~~)")


def split_complete_blocks(text: str) -> int:
    """Return how much of a growing Markdown text will not change any more.

    Blocks end at a blank line outside a code fence.
    """
    fenced, end, position = False, 0, 0
    for line in text.splitlines(keepends=True):
        position += len(line)
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced and not line.strip() and line.endswith("\n"):
            end = position
    return end


def clip(text: str, width: int) -> str:
    """Cut a text to ``width`` columns; Chinese, Japanese and Korean letters take two."""
    if cell_len(text) <= width:
        return text
    return set_cell_size(text, max(0, width - 1)) + "…"


def pad(text: str, width: int) -> str:
    """Fill a text up to ``width`` columns."""
    return text + " " * max(0, width - cell_len(text))
