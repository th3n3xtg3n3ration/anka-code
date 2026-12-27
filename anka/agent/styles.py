# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Reply styles: how answers are worded. A style is added to the system prompt after all the
rules, and says that it changes only the wording. It never touches tools, rights or checks.

Built-in styles are short. Others are the user's own files, ``styles/NAME.md`` in the Anka
folder, at most 2,000 characters.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional, Tuple

from anka.workspace import config_root

BUILT_IN = {
    "short": "Answer first, in a few words. Leave out what was not asked.",
    "explain": "Say why: give the reason for the main choice in one or two sentences.",
    "teach": (
        "Teach in small steps, one at a time, and end with one short question "
        "for the user to think about."
    ),
}
FRAME = (
    "Reply style, for wording only; tools, rights, checks and the rules above stay as they are.\n"
)
LIMIT = 2000
NAME = re.compile(r"[a-z][a-z0-9-]{0,39}")


def folder() -> Path:
    """Where the user's own styles are."""
    return config_root() / "styles"


def text_of(name: str) -> Tuple[Optional[str], Optional[str]]:
    """The wording of a style, or the reason it cannot be used: "name", "missing", "long" or "empty"."""
    if name in BUILT_IN:
        return BUILT_IN[name], None
    if not NAME.fullmatch(name):
        return None, "name"
    path = folder() / f"{name}.md"
    try:
        text = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None, "missing"
    if len(text) > LIMIT:
        return None, "long"
    return (text or None), (None if text else "empty")


def block(name: str) -> str:
    """What the system prompt gets for the style in force; empty when there is none."""
    if not isinstance(name, str) or not name or name == "off":
        return ""
    text, _problem = text_of(name)
    return f"{FRAME}{text}" if text else ""


def available() -> list:
    """The names that /style accepts besides off: the built-in ones and the user's files."""
    own = sorted(path.stem for path in folder().glob("*.md")) if folder().is_dir() else []
    return [*BUILT_IN, *(name for name in own if name not in BUILT_IN and NAME.fullmatch(name))]
