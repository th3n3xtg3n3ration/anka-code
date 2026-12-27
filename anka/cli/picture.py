# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/copy picture: an answer as one SVG picture, written on this computer.

The text is escaped, keys are masked as on the screen, long lines wrap, and the picture has a
limit of lines, so that a very long answer does not make a very large file. Nothing is sent.
"""

from __future__ import annotations

import html
import re
import textwrap
from typing import List

from anka.screen.privacy import clean_text, redact

WIDTH_CHARS = 92
MAX_LINES = 300
LINE_HEIGHT = 20
PADDING = 24
FONT_SIZE = 14
CHAR_WIDTH = 8.4  # Monospace: a little over half the font size.
FENCE = re.compile(r"^\s*(```|~~~)")
MIN_CHARS = 24  # A short answer still gets a readable width.
TEXT_BASE = 14  # From the top of a line to its baseline: the text sits in the line.


def wrapped(text: str) -> List[str]:
    lines: List[str] = []
    # The fence lines of a code block are marks for the reader of Markdown, not text of the picture.
    plain = [
        line for line in redact(clean_text(text, 200_000)).splitlines() if not FENCE.match(line)
    ]
    for line in plain or [""]:
        lines += textwrap.wrap(
            line, WIDTH_CHARS, break_long_words=True, replace_whitespace=False
        ) or [""]
    if len(lines) > MAX_LINES:
        lines = lines[:MAX_LINES] + ["[…]"]
    return lines


def svg(text: str) -> str:
    """The answer as an SVG document: plain text on white, in a monospace font.

    The picture is as wide as its longest line (never wider than WIDTH_CHARS) and as tall as its
    lines, with the same margin on every side, so that a short answer is not a large white square.
    """
    lines = wrapped(text)
    longest = max((len(line) for line in lines), default=0)
    columns = max(MIN_CHARS, min(WIDTH_CHARS, longest))
    width = int(columns * CHAR_WIDTH + 2 * PADDING)
    height = int(len(lines) * LINE_HEIGHT + 2 * PADDING)
    rows = "".join(
        f'<text x="{PADDING}" y="{PADDING + index * LINE_HEIGHT + TEXT_BASE}" xml:space="preserve">'
        f"{html.escape(line, quote=True)}</text>"
        for index, line in enumerate(lines)
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">'
        f'<rect width="100%" height="100%" fill="#ffffff"/>'
        f'<g font-family="Menlo, Consolas, monospace" font-size="{FONT_SIZE}" fill="#1f2328">'
        f"{rows}</g></svg>\n"
    )
