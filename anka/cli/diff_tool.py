# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/diff tool: the changes open in a diff tool the user named in their own settings.

The name is one word that git knows as a difftool. It is passed as an argument, never through a
shell, and a name that is not a plain word is refused. A project's own files cannot name a tool:
that setting is read from the user's file only (see PERSONAL_SETTINGS in config/manager.py).
"""

from __future__ import annotations

import re
from typing import List

from anka.cli.language import t

NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,39}")


def valid(name: str) -> bool:
    return bool(NAME.fullmatch(name))


def command(name: str, base: str) -> List[str]:
    """The git command that opens the changes against ``base`` in the named tool."""
    if not valid(name):
        raise ValueError(
            t("a diff tool name is one word of letters, digits, dots, dashes and underscores")
        )
    return ["git", "difftool", "--no-prompt", f"--tool={name}", base]
