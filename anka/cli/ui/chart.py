# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Draw a bar chart from data in an answer, with text characters.

The model writes a ```chart block holding JSON with a title, labels and values. Nothing in it
is run or fetched; a block that does not fit the plain shape is None, and the caller shows it
as the text it is.
"""

from __future__ import annotations

import json
import math
from typing import Any, Dict, Optional

from rich.cells import cell_len

MAX_BARS = 20
MAX_LABEL = 30  # Cells; a longer label is cut with an ellipsis.
BAR_MAX = 40  # Cells of the longest bar.
MAX_TITLE = 80
BLOCK = "█"


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0:  # Negative bars are not drawn; the text says so.
        return None
    return float(value)


def _parse(source: str) -> Optional[Dict[str, Any]]:
    try:
        spec = json.loads(source)
    except ValueError:
        return None
    if not isinstance(spec, dict):
        return None
    labels, values, title = spec.get("labels"), spec.get("values"), spec.get("title", "")
    if not isinstance(labels, list) or not isinstance(values, list) or not isinstance(title, str):
        return None
    if not 1 <= len(labels) <= MAX_BARS or len(labels) != len(values) or len(title) > MAX_TITLE:
        return None
    if not all(isinstance(label, str) for label in labels):
        return None
    numbers = [_number(value) for value in values]
    if any(number is None for number in numbers):
        return None
    return {"title": title, "labels": labels, "values": numbers}


def _clean(text: str) -> str:
    # Control characters from the model must not drive the terminal.
    return "".join(char if char.isprintable() else "�" for char in text)


def _cut(label: str) -> str:
    if cell_len(label) <= MAX_LABEL:
        return label
    return label[: MAX_LABEL - 1] + "…"


def _shown(number: float) -> str:
    return str(int(number)) if number.is_integer() else f"{number:.2f}".rstrip("0").rstrip(".")


def draw(source: str) -> Optional[str]:
    """Return the chart as text, or None when the block is not a plain chart."""
    spec = _parse(source)
    if spec is None:
        return None
    labels = [_cut(_clean(" ".join(label.split()))) for label in spec["labels"]]
    width = max(cell_len(label) for label in labels)
    peak = max(spec["values"]) or 1.0
    lines = [_clean(spec["title"])] if spec["title"] else []
    for label, number in zip(labels, spec["values"]):
        length = round(number / peak * BAR_MAX) if number else 0
        if number and length == 0:
            length = 1  # A small value still shows as a bar.
        padded = label + " " * (width - cell_len(label))
        lines.append(f"{padded}  {BLOCK * length} {_shown(number)}".rstrip())
    if max(cell_len(line) for line in lines) > 120:
        return None
    return "\n".join(lines)
