# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Find Python code by its shape and rewrite it, with $name for any part.

A pattern is Python code in which $name stands for any one expression or statement; the
same name must match the same code each time. Only Python is read as a tree; other
languages are refused rather than matched by text, which would change strings and comments.
"""

import ast
import re
from dataclasses import dataclass
from typing import Dict, List, Tuple

META = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)")
PREFIX = "__anka_mv_"  # A name no program in the project is likely to use.


@dataclass
class Match:
    start: int  # Character offsets in the source.
    end: int
    binds: Dict[str, str]  # Name to the code it stood for.


def compile_pattern(pattern: str) -> Tuple[ast.AST, bool]:
    """Return the pattern's tree and whether it is an expression; ValueError if not Python."""
    text = META.sub(lambda m: PREFIX + m.group(1), pattern.strip())
    try:
        return ast.parse(text, mode="eval").body, True
    except SyntaxError:
        pass
    try:
        body = ast.parse(text, mode="exec").body
    except SyntaxError as exc:
        raise ValueError(f"the pattern is not Python: {exc.msg}") from exc
    if len(body) != 1:
        raise ValueError("the pattern must be one expression or one statement")
    return body[0], False


def check(pattern: str, template: str) -> None:
    """Refuse a pattern that is not Python, or a rewrite that uses a name the pattern does not bind."""
    compile_pattern(pattern)
    bound = set(META.findall(pattern))
    for name in META.findall(template):
        if name not in bound and name != "_":
            raise ValueError(f"${name} in the rewrite is not a name the pattern binds")


def _same(pattern: object, node: object, binds: Dict[str, ast.AST]) -> bool:
    if isinstance(pattern, ast.Name) and pattern.id.startswith(PREFIX):
        name = pattern.id[len(PREFIX) :]
        if name == "_":  # Matches anything and binds nothing.
            return True
        if name in binds:
            return ast.dump(binds[name]) == ast.dump(node)  # type: ignore[arg-type]
        binds[name] = node  # type: ignore[assignment]
        return True
    if type(pattern) is not type(node):
        return False
    if isinstance(pattern, ast.AST):
        for field in pattern._fields:
            if field == "ctx":  # Load or Store follows from where the code stands.
                continue
            if not _same(getattr(pattern, field), getattr(node, field), binds):
                return False
        return True
    if isinstance(pattern, list):
        return len(pattern) == len(node) and all(  # type: ignore[arg-type]
            _same(a, b, binds)
            for a, b in zip(pattern, node)  # type: ignore[arg-type]
        )
    return pattern == node


def _line_starts(source: str) -> List[int]:
    starts, total = [0], 0
    for line in source.splitlines(keepends=True):
        total += len(line)
        starts.append(total)
    return starts


def _offset(source: str, starts: List[int], line: int, col_bytes: int) -> int:
    # The tree counts columns in bytes of UTF-8; the text is counted in characters.
    text = source[starts[line - 1] : starts[line] if line < len(starts) else len(source)]
    return starts[line - 1] + len(text.encode("utf-8")[:col_bytes].decode("utf-8", "ignore"))


def find(source: str, pattern: str) -> List[Match]:
    """Every place of the source with the pattern's shape, outermost first, none inside another."""
    root, is_expression = compile_pattern(pattern)
    tree = ast.parse(source)
    kind = ast.expr if is_expression else ast.stmt
    starts = _line_starts(source)
    found: List[Match] = []
    for node in ast.walk(tree):
        if not isinstance(node, kind):
            continue
        binds: Dict[str, ast.AST] = {}
        if _same(root, node, binds):
            begin = _offset(source, starts, node.lineno, node.col_offset)
            end = _offset(source, starts, node.end_lineno, node.end_col_offset)
            found.append(Match(begin, end, {k: _segment(source, v) for k, v in binds.items()}))
    found.sort(key=lambda item: (item.start, -item.end))
    kept: List[Match] = []
    for item in found:
        if not kept or item.start >= kept[-1].end:
            kept.append(item)
    return kept


def _segment(source: str, node: ast.AST) -> str:
    return ast.get_source_segment(source, node) or ""  # type: ignore[arg-type]


def rewrite(source: str, pattern: str, template: str) -> Tuple[str, int]:
    """Return the source with each match replaced, and how many; the result must parse."""
    check(pattern, template)
    matches = find(source, pattern)
    if not matches:
        return source, 0
    out = source
    for item in reversed(matches):
        text = META.sub(lambda m, binds=item.binds: binds.get(m.group(1), ""), template)
        out = out[: item.start] + text + out[item.end :]
    try:
        ast.parse(out)
    except SyntaxError as exc:
        raise ValueError(f"the rewrite gives code that does not parse: {exc.msg}") from exc
    return out, len(matches)
