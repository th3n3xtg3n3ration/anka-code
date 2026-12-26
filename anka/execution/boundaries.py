# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Turn the limits in new code the other way, to see whether any test notices.

That a line ran does not show that its result was checked. ``x || 1`` treats 0 like a missing
value and ``x ?? 1`` does not; if the tests pass with both, nobody has decided which is right.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from typing import Dict, Iterator, List, Sequence, Tuple

from anka.execution.changes import FileChange, decides_tests
from anka.execution.untested import SCRIPTS, new_lines

MAX_TRIES = 6
MAX_LINE_CHARS = 120
OTHER = {"<": "<=", "<=": "<", ">": ">=", ">=": ">"}
JOINS = {"&&": "||", "||": "&&"}
# The spaces keep out types such as Array<string>, arrows, and shifts.
LIMIT = re.compile(r"(?<=\s)(<=|>=|<|>)(?=\s)")
JOIN = re.compile(r"(?<=\s)(&&|\|\|)(?=\s)")
# Not for a default that counts as missing itself: there both ways mostly mean the same.
DEFAULT = re.compile(r"\|\|(?=\s+(?:\"[^\"\n]|'[^'\n]|`[^`\n]|0?\.?[1-9]|true\b))")
# A tag of JSX that is still open, with or without attributes. Values in braces are cut out before.
OPEN_TAG = re.compile(r"<[A-Za-z][\w.:-]*(?:\s[^<>{}]*)?\Z")
IN_BRACES = re.compile(r"\{[^{}]*\}")
MAX_TAG_CHARS = 2_000
# Strings and comments, whose content is no code. A quote ends at the latest with its line.
TEXT = re.compile(
    r"//[^\n]*|/\*.*?(?:\*/|\Z)|\"(?:\\.|[^\"\\\n])*\"?|'(?:\\.|[^'\\\n])*'?|`(?:\\.|[^`\\])*`?",
    re.DOTALL,
)
# Defaults come first, because their mistakes are the most common, then limits.
DEFAULTS, LIMITS, JOINED = range(3)


@dataclass(frozen=True)
class Twist:
    """A change with one limit turned the other way."""

    path: str
    line: int
    was: str
    now: str
    change: FileChange


def twists(changes: Sequence[FileChange], untested: Dict[str, List[int]]) -> List[Twist]:
    """Return the most telling ones; lines that no test runs are reported already."""
    found: List[Tuple[int, int, Twist]] = []
    for change in changes:
        if change.after is None or decides_tests(change.path):
            continue
        if change.path.endswith(".py"):
            edits = _python(change.after)
        elif change.path.endswith((".go", *SCRIPTS)):
            edits = _by_text(change.after, change.path.endswith(".go"))
        else:
            continue
        lines = new_lines(change) - set(untested.get(change.path, ()))
        for kind, start, end, text in edits:
            line = change.after.count(b"\n", 0, start) + 1
            if line not in lines:
                continue
            after = change.after[:start] + text + change.after[end:]
            twisted = FileChange(change.path, change.before, after, change.mode)
            was, now = _line_at(change.after, start), _line_at(after, start)
            found.append((kind, len(found), Twist(change.path, line, was, now, twisted)))
    return [twist for _kind, _place, twist in sorted(found, key=lambda one: one[:2])][:MAX_TRIES]


def _line_at(content: bytes, place: int) -> str:
    start = content.rfind(b"\n", 0, place) + 1
    line = content[start:].split(b"\n", 1)[0].decode("utf-8", "replace").strip("\ufeff \t\r")
    return line if len(line) <= MAX_LINE_CHARS else line[:MAX_LINE_CHARS] + "…"


Edit = Tuple[int, int, int, bytes]


def _by_text(content: bytes, is_go: bool) -> Iterator[Edit]:
    # One character per byte, so that places in both are the same.
    source = content.decode("latin-1")
    code = TEXT.sub(lambda text: text[0][0] + re.sub(r"[^\n]", "_", text[0][1:]), source)
    defaults = set()
    if not is_go:
        for match in DEFAULT.finditer(source):
            if code[match.start() : match.end()] == "||":
                defaults.add(match.start())
                yield DEFAULTS, match.start(), match.end(), b"??"
    for match in LIMIT.finditer(code):
        if not is_go and match[1] == ">" and _ends_tag(code[: match.start()]):
            continue
        yield LIMITS, match.start(), match.end(), OTHER[match[1]].encode()
    for match in JOIN.finditer(code):
        if match.start() not in defaults:
            yield JOINED, match.start(), match.end(), JOINS[match[1]].encode()


def _ends_tag(before: str) -> bool:
    """Whether the next ">" ends a tag of JSX or a list of types; ">=" would only be more text."""
    if not before.rpartition("\n")[2].strip():
        return True  # Alone in front of a line, where formatters put such an end.
    before = before[-MAX_TAG_CHARS:].replace("=>", "")
    while IN_BRACES.search(before):
        before = IN_BRACES.sub("", before)
    return OPEN_TAG.search(before) is not None


def _python(content: bytes) -> Iterator[Edit]:
    try:
        content.decode("utf-8")  # Python counts places in it, whatever the file is written in.
        tree = ast.parse(content)
    except (SyntaxError, ValueError):  # Such as syntax newer than Anka's own Python.
        return
    starts = [0]
    for line in content.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))
    # The byte order mark counts for places in the file, but not for Python.
    mark = 3 if content.startswith(b"\xef\xbb\xbf") else 0

    def span(node: ast.expr) -> Tuple[int, int]:
        first = starts[node.lineno - 1] + node.col_offset + (mark if node.lineno == 1 else 0)
        last_line = node.end_lineno or node.lineno
        last = starts[last_line - 1] + (node.end_col_offset or 0) + (mark if last_line == 1 else 0)
        return first, last

    nodes: List[ast.AST] = [tree]
    while nodes:
        node = nodes.pop(0)
        if isinstance(node, ast.JoinedStr):
            continue  # Before 3.12, Python does not know the places inside.
        nodes += ast.iter_child_nodes(node)
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            start, end = span(node.left)[1], span(node.comparators[0])[0]
            sign = re.search(rb"[<>]=?", content[start:end])
            if sign and isinstance(node.ops[0], (ast.Lt, ast.LtE, ast.Gt, ast.GtE)):
                other = OTHER[sign[0].decode()].encode()
                yield LIMITS, start + sign.start(), start + sign.end(), other
        elif isinstance(node, ast.BoolOp) and len(node.values) == 2:
            left, right = node.values
            is_or = isinstance(node.op, ast.Or)
            if is_or and isinstance(right, ast.Constant):
                if right.value and isinstance(left, (ast.Name, ast.Attribute, ast.Subscript)):
                    value = content[slice(*span(left))]
                    default = content[slice(*span(right))]
                    yield (
                        DEFAULTS,
                        *span(node),
                        b"(%s if %s is None else %s)"
                        % (
                            default,
                            value,
                            value,
                        ),
                    )
                continue
            start, end = span(left)[1], span(right)[0]
            word = re.search(rb"\b(?:and|or)\b", content[start:end])
            if word:
                other = b"and" if is_or else b"or"
                yield JOINED, start + word.start(), start + word.end(), other
