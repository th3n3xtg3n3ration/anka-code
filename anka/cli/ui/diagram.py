# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Draw small Mermaid flowcharts and sequence diagrams with text characters.

Only a plain subset is drawn. Anything else returns None, and the caller shows the
source text, so a diagram is never guessed at.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from rich.cells import cell_len

# Larger ones are easier to read as text.
MAX_LINES, MAX_LINE = 60, 200

NAME = r"[A-Za-z_][\w.]*"
SHAPE = r"(?:\s*\[[^\]]*\]|\s*\([^)]*\)|\s*\{[^}]*\})?"
NODE = re.compile(rf"^\s*({NAME})\s*(?:\[([^\]]*)\]|\(([^)]*)\)|\{{([^}}]*)\}})\s*;?\s*$")
EDGE = re.compile(
    rf"^\s*(?P<src>{NAME}){SHAPE}\s*"
    r"(?:-->|---|==>|--\s*(?P<text>[^-|]+?)\s*-->)\s*"
    rf"(?:\|(?P<label>[^|]*)\|\s*)?(?P<dst>{NAME}){SHAPE}\s*;?\s*$"
)
SHAPED = re.compile(rf"({NAME})\s*(?:\[([^\]]*)\]|\(([^)]*)\)|\{{([^}}]*)\}})")
PARTICIPANT = re.compile(rf"^\s*(?:participant|actor)\s+({NAME})(?:\s+as\s+(.+))?$")
MESSAGE = re.compile(
    rf"^\s*(?P<src>{NAME})\s*(?P<arrow>-->>|->>|-->|->)\s*(?P<dst>{NAME})\s*"
    r"(?::\s*(?P<text>.*))?$"
)


def draw(source: str) -> Optional[str]:
    """Return the drawing of a Mermaid source, or None when it is not drawn."""
    lines = [line.strip() for line in source.splitlines()]
    lines = [line for line in lines if line and not line.startswith("%%")]
    if not lines or len(lines) > MAX_LINES or max(map(len, lines)) > MAX_LINE:
        return None
    if any(
        cell_len(line) != len(line) for line in lines
    ):  # Letters of two columns would shift the lines.
        return None
    head = lines[0]
    if re.match(r"^(flowchart|graph)\s+(TD|TB|LR)\s*;?$", head):
        drawn = _flow(lines[1:])
    elif head == "sequenceDiagram":
        drawn = _sequence(lines[1:])
    else:
        return None
    return drawn or None


def _clean(label: str) -> str:
    return label.strip().strip('"').strip()


def _flow(lines: List[str]) -> Optional[str]:
    labels: Dict[str, str] = {}
    order: List[str] = []
    edges: List[Tuple[str, str, str]] = []
    for line in lines:
        for shape in SHAPED.finditer(line):
            labels.setdefault(shape.group(1), _clean(next(filter(None, shape.groups()[1:]), "")))
        edge = EDGE.match(line)
        if edge is None:
            node = NODE.match(line)
            if node is None:
                return None
            shape = next(group for group in node.groups()[1:] if group is not None)
            labels.setdefault(node.group(1), _clean(shape))
            if node.group(1) not in order:
                order.append(node.group(1))
            continue
        for name in (edge.group("src"), edge.group("dst")):
            if name not in order:
                order.append(name)
        label = edge.group("label") or edge.group("text") or ""
        edges.append((edge.group("src"), edge.group("dst"), _clean(label)))
    if not order:
        return None
    text = {name: labels.get(name, name) for name in order}
    out: List[str] = []
    for name in order:
        out.append(f"[{text[name]}]")
        mine = [edge for edge in edges if edge[0] == name]
        for index, (_, dst, label) in enumerate(mine):
            mark = "└" if index == len(mine) - 1 else "├"
            middle = f" {label} ─" if label else "──"
            out.append(f"  {mark}{middle}▶ [{text.get(dst, dst)}]")
    return "\n".join(out)


def _sequence(lines: List[str]) -> Optional[str]:
    names: List[str] = []
    shown: Dict[str, str] = {}
    messages: List[Tuple[str, str, str]] = []
    for line in lines:
        part = PARTICIPANT.match(line)
        if part:
            if part.group(1) not in names:
                names.append(part.group(1))
            shown[part.group(1)] = _clean(part.group(2) or part.group(1))
            continue
        match = MESSAGE.match(line)
        if match is None or match.group("src") == match.group("dst"):
            return None
        for name in (match.group("src"), match.group("dst")):
            if name not in names:
                names.append(name)
        messages.append((match.group("src"), match.group("dst"), _clean(match.group("text") or "")))
    if not messages:
        return None
    heads = [shown.get(name, name) for name in names]
    width = max(14, max(len(head) for head in heads) + 4)
    width = max(width, max(len(text) for _, _, text in messages) + 6)
    column = {name: index * width + width // 2 for index, name in enumerate(names)}
    total = len(names) * width

    def lifelines() -> List[str]:
        row = [" "] * total
        for x in column.values():
            row[x] = "│"
        return row

    head_row = [" "] * total
    for name, head in zip(names, heads):
        start = column[name] - len(head) // 2
        for i, char in enumerate(head):
            if 0 <= start + i < total:
                head_row[start + i] = char
    out = ["".join(head_row).rstrip()]
    for src, dst, text in messages:
        label_row = lifelines()
        arrow_row = lifelines()
        left, right = sorted((column[src], column[dst]))
        for x in range(left + 1, right):
            arrow_row[x] = "─"
        if column[src] < column[dst]:
            arrow_row[right - 1] = "▶"
        else:
            arrow_row[left + 1] = "◀"
        start = (left + right) // 2 - len(text) // 2
        for i, char in enumerate(text):
            label_row[start + i] = char
        out.append("".join(label_row).rstrip())
        out.append("".join(arrow_row).rstrip())
    out.append("".join(lifelines()).rstrip())
    return "\n".join(out)
