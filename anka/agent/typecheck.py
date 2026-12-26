# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Type checkers that run without setup, when the project shows it already uses one.

Only used when the user configured no `lint`. Each checker checks the whole project,
so it is limited in time, and one that is too slow is switched off for the session.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import List

# Whole-project checkers are slower than a linter on a few files, so they get less time.
CHECK_SECONDS = 20.0
PROJECT_TOOL_FOLDERS = (".venv/bin", "venv/bin", "node_modules/.bin")


@dataclass(frozen=True)
class Checker:
    """One command; `whole` checkers take no file names, they read the project's own config."""

    patterns: str
    command: str
    whole: bool = False


def _has_tool(root: Path, name: str) -> bool:
    """A tool the project ships counts only as a file here; it runs in the sandbox later."""
    if any((root / folder / name).is_file() for folder in PROJECT_TOOL_FOLDERS):
        return True
    return shutil.which(name) is not None


def _mentions(path: Path, marker: str) -> bool:
    try:
        return marker in path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


def detect(root: Path) -> List[Checker]:
    """Return the checkers the project evidently uses, one per language at most."""
    found: List[Checker] = []
    if _has_tool(root, "pyright") and (
        (root / "pyrightconfig.json").is_file()
        or _mentions(root / "pyproject.toml", "[tool.pyright]")
    ):
        found.append(Checker("*.py,*.pyi", "pyright", whole=True))
    elif _has_tool(root, "mypy") and (
        (root / "mypy.ini").is_file()
        or (root / ".mypy.ini").is_file()
        or _mentions(root / "pyproject.toml", "[tool.mypy]")
        or _mentions(root / "setup.cfg", "[mypy")
    ):
        found.append(Checker("*.py", "mypy .", whole=True))
    # Only the project's own compiler: a global tsc may be another version.
    if (root / "tsconfig.json").is_file() and (root / "node_modules/.bin/tsc").is_file():
        found.append(Checker("*.ts,*.tsx,*.mts,*.cts", "tsc --noEmit -p .", whole=True))
    if (root / "go.mod").is_file() and shutil.which("go") is not None:
        found.append(Checker("*.go", "go vet ./...", whole=True))
    return found
