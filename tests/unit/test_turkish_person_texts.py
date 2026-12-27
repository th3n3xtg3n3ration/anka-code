# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Every sentence a person reads in the console is in Turkish too.

A raised or printed sentence of more than three words must have a Turkish entry
(or be wrapped in ``t()`` with a key that has one). Model-only texts are not here:
they are tool results the model reads, and they stay English on purpose.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from anka.cli import language

ROOT = Path(__file__).resolve().parents[2] / "anka"

# Modules a person reads from: console commands, plain sentences, the desktop and phone
# windows and the command line. Left out on purpose (their texts go to the model):
#   anka/cli/crew*.py, approver.py, look.py   – another person is changing them now
# Sentences that go to the model too (mcp_oauth) are Say(...) texts: the test checks their keys.
PERSON_FILES = sorted(
    [
        str(p.relative_to(ROOT))
        for p in (ROOT / "cli").rglob("*.py")
        if not re.match(r"(crew|approver|look)", p.name)
    ]
    + ["screen/server.py", "conversation/session.py", "agent/mcp_oauth.py", "agent/mcp_http.py"]
)

# Model-only, not in this list: anka/agent/*.py (tool results and argument checks),
# anka/conversation/tools.py (sandbox answers to the model), anka/screen/__init__.py
# (a missing attribute is a programming error, not a sentence).

_TAGS = re.compile(r"\[/?[^\]]*\]")


def _words(text: str) -> int:
    """Words of letters only: placeholders, symbols and rich markup do not count."""
    return len(re.findall(r"[^\W\d_]{2,}", _TAGS.sub(" ", re.sub(r"\{[^}]*\}", " ", text))))


def _text(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
    return None


def _problems(path: Path) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) and node.exc.args:
            arg = node.exc.args[0]
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "print"
            and node.args
        ):
            arg = node.args[0]
        else:
            continue
        if isinstance(arg, ast.Call) and getattr(arg.func, "id", "") == "Say" and arg.args:
            key = _text(arg.args[0])
            if key is not None and key not in language.TURKISH and _words(key) > 3:
                found.append(f"{node.lineno}: Say() key has no Turkish: {key[:80]}")
            continue
        if isinstance(arg, ast.Call) and getattr(arg.func, "id", "") == "t" and arg.args:
            key = _text(arg.args[0])
            if key is not None and key not in language.TURKISH and _words(key) > 3:
                found.append(f"{node.lineno}: t() key has no Turkish: {key[:80]}")
            continue
        text = _text(arg)
        if text and _words(text) > 3 and text not in language.TURKISH:
            found.append(f"{node.lineno}: {text[:80]}")
    return found


def test_person_modules_have_turkish_for_their_sentences():
    failures = {}
    for name in PERSON_FILES:
        problems = _problems(ROOT / name)
        if problems:
            failures[name] = problems
    assert not failures, "\n".join(
        f"{name}: {p}" for name, items in failures.items() for p in items
    )
