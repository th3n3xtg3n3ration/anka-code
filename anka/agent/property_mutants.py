# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Small changes of Python code that a property must notice: + and -, a number off by one, and a
return value replaced by an empty one of its kind. The limits and joins are boundaries.py's.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple


@dataclass(frozen=True)
class Mutant:
    path: str
    line: int
    was: str
    now: str
    after: bytes


def _offsets(data: bytes) -> List[int]:
    starts, position = [0], 0
    for line in data.split(b"\n"):
        position += len(line) + 1
        starts.append(position)
    return starts


def _empty(node: ast.expr) -> Optional[bytes]:
    """An empty value of the same kind; None when the kind is not known."""
    if isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, bool):
            return b"False" if value else None
        if isinstance(value, str):
            return b'""'
        if isinstance(value, (int, float)):
            return b"0.0" if isinstance(value, float) else b"0"
        return None
    if isinstance(node, ast.List):
        return b"[]"
    if isinstance(node, ast.Dict):
        return b"{}"
    if isinstance(node, ast.Tuple):
        return b"()"
    if isinstance(node, (ast.Name, ast.Call, ast.Attribute, ast.Subscript, ast.BinOp)):
        return b"None"
    return None


def _edits(tree: ast.AST, data: bytes) -> List[Tuple[int, int, bytes]]:
    starts = _offsets(data)

    def place(line: int, column: int) -> int:
        return starts[line - 1] + column

    found: List[Tuple[int, int, bytes]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
            left, right = node.left, node.right
            if left.end_lineno != right.lineno:
                continue
            gap = data[
                place(left.end_lineno, left.end_col_offset) : place(right.lineno, right.col_offset)
            ]
            # Only the operator and brackets lie between the two operands.
            for index, byte in enumerate(gap):
                if byte in b"+-":
                    spot = place(left.end_lineno, left.end_col_offset) + index
                    found.append((spot, spot + 1, b"-" if byte == ord("+") else b"+"))
                    break
        elif isinstance(node, ast.Constant) and type(node.value) is int:
            if node.lineno == node.end_lineno:
                start = place(node.lineno, node.col_offset)
                end = place(node.end_lineno, node.end_col_offset)
                found.append((start, end, str(node.value + 1).encode()))
        elif isinstance(node, ast.Return) and node.value is not None:
            value = node.value
            if value.lineno == value.end_lineno:
                empty = _empty(value)
                if (
                    empty is not None
                    and data[
                        place(value.lineno, value.col_offset) : place(
                            value.end_lineno, value.end_col_offset
                        )
                    ]
                    != empty
                ):
                    found.append(
                        (
                            place(value.lineno, value.col_offset),
                            place(value.end_lineno, value.end_col_offset),
                            empty,
                        )
                    )
    return found


def python_mutants(path: str, data: bytes) -> List[Mutant]:
    """Changed copies of one Python file; a change that does not compile is left out."""
    try:
        tree = ast.parse(data.decode("utf-8"))
    except (SyntaxError, ValueError):
        return []
    lines = data.decode("utf-8").splitlines()
    mutants: List[Mutant] = []
    for start, end, new in sorted(set(_edits(tree, data))):
        after = data[:start] + new + data[end:]
        if after == data:
            continue
        try:
            compile(after.decode("utf-8"), path, "exec")
        except (SyntaxError, ValueError):
            continue
        line = data.count(b"\n", 0, start) + 1
        now = after.decode("utf-8", "replace").split("\n")[line - 1].strip()
        was = lines[line - 1].strip() if line - 1 < len(lines) else ""
        mutants.append(Mutant(path, line, was, now, after))
    return mutants


def combined(first: Sequence[Mutant], second: Sequence[Mutant], most: int) -> List[Mutant]:
    """Both kinds, taken in turn, so that neither crowds the other out; at most ``most``."""
    out: List[Mutant] = []
    for index in range(max(len(first), len(second))):
        out.extend(seq[index] for seq in (first, second) if index < len(seq))
    return out[:most]
