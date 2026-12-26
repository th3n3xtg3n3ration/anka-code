# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Files named in a request, the way people write them and terminals paste them."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Match, Pattern

from anka.execution.process import WINDOWS


def mention(ending: str) -> Pattern[str]:
    """Match a name in quotes, or one that starts like a path or with "@".

    Terminals escape the spaces of dropped files, except on Windows, where a backslash
    separates folders. Only plain spaces separate words: macOS puts others into names.
    """
    start = r"@|~[\\/]|[A-Za-z]:[\\/]" if WINDOWS else r"@|~/|/"
    letter = r"[^ \t\n'\"]" if WINDOWS else r"(?:\\.|[^\\ \t\n'\"])"
    return re.compile(
        rf"""(?:^|(?<=[\s(]))(?:
            @?'(?P<single>[^'\n]+{ending})' |
            @?"(?P<double>[^"\n]+{ending})" |
            (?P<plain>(?:{start}){letter}*?{ending})(?!\w)
        )""",
        re.IGNORECASE | re.VERBOSE,
    )


def is_existing_file(path: Path) -> bool:
    """Say whether a file is there; quoted text can be too long for a name."""
    try:
        return path.is_file()
    except (OSError, ValueError):
        return False


def mentioned_path(match: Match[str], root_path: Path) -> Path:
    """Return the file a match means."""
    name = match["single"] or match["double"] or match["plain"]
    if match["plain"] and not WINDOWS:
        name = re.sub(r"\\(.)", r"\1", name)
    return root_path / Path(name[1:] if name.startswith("@") else name).expanduser()
