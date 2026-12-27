# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tables in an answer: found, and copied as CSV or as Markdown. Read only."""

from __future__ import annotations

import csv
import io
import re
from typing import List

Table = List[List[str]]
ROW = re.compile(r"^\s*\|.*\|\s*$")
SEPARATOR = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$")
MAX_ROWS = 2_000


def _cells(line: str) -> List[str]:
    """The cells of a pipe row; a \\| inside a cell is a bar, not a cell border."""
    body = line.strip()
    body = body[1:] if body.startswith("|") else body
    body = body[:-1] if body.endswith("|") and not body.endswith("\\|") else body
    cells, current, escaped = [], [], False
    for char in body:
        if escaped:
            current.append(char if char == "|" else "\\" + char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == "|":
            cells.append("".join(current).strip())
            current = []
        else:
            current.append(char)
    if escaped:
        current.append("\\")
    cells.append("".join(current).strip())
    return cells


def find_tables(text: str) -> List[Table]:
    """Every pipe table of a text, in order: a header row, a separator, then rows."""
    lines = (text or "").splitlines()
    tables: List[Table] = []
    index = 0
    while index + 1 < len(lines):
        if ROW.match(lines[index]) and SEPARATOR.match(lines[index + 1]):
            rows = [_cells(lines[index])]
            index += 2
            while index < len(lines) and ROW.match(lines[index]) and len(rows) < MAX_ROWS:
                rows.append(_cells(lines[index]))
                index += 1
            width = len(rows[0])
            tables.append([(row + [""] * width)[:width] for row in rows])
        else:
            index += 1
    return tables


def to_csv(table: Table) -> str:
    """The table as CSV; every cell is quoted when it needs to be, and the text is kept as it is."""
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(table)
    return out.getvalue()


def to_markdown(table: Table) -> str:
    """The table as Markdown, with its bars in the cells escaped again."""
    if not table:
        return ""

    def row(cells: List[str]) -> str:
        return "| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |"

    lines = [row(table[0]), "|" + "|".join(" --- " for _ in table[0]) + "|"]
    lines += [row(cells) for cells in table[1:]]
    return "\n".join(lines) + "\n"
