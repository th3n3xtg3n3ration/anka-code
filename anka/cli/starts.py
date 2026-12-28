# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Three ways to start in an empty conversation, from what the project shows; rules only.

A start is a request the user can send as it is. It is only offered when the facts of the project
make it plain: a test runner is set up, a README has no install part, an open TODO is in the
project's text, or changes are not committed. Nothing is run, nothing beyond a few files is read,
and no model is asked. Typing in the box hides the starts; a digit puts one in the box, unsent.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import List, Optional, Tuple

from anka.cli.language import t

Start = Tuple[str, str]  # (the words shown, the request put in the box)

MAX_READ = 200_000
MAX_FILES = 300
MAX_STARTS = 3
TEST_FILES = ("pytest.ini", "tox.ini", "jest.config.js", "jest.config.ts", "Makefile")
INSTALL_HEADING = re.compile(
    r"^#+\s*(install|installation|setup|getting started|kurulum)\b", re.IGNORECASE | re.MULTILINE
)
TODO = re.compile(r"\b(?:TODO|FIXME)\b[:\s]*(.*)")
SKIP_DIRS = {".git", "node_modules", "venv", ".venv", "dist", "build", "__pycache__", ".anka"}
TEXT_SUFFIXES = {".py", ".md", ".js", ".ts", ".go", ".rs", ".txt"}


def _read(path: Path) -> str:
    try:
        return (
            path.read_text(encoding="utf-8", errors="replace")[:MAX_READ] if path.is_file() else ""
        )
    except OSError:
        return ""


def _open_todo(root: Path) -> Optional[Tuple[str, int, str]]:
    """The first TODO or FIXME with words in the project's text files, and where it is."""
    checked = 0
    for folder, names, files in os.walk(root):
        names[:] = sorted(name for name in names if name not in SKIP_DIRS)  # Pruned, not walked.
        for name in sorted(files):
            path = Path(folder) / name
            if path.suffix not in TEXT_SUFFIXES:
                continue
            checked += 1
            if checked > MAX_FILES:
                return None
            for number, line in enumerate(_read(path).splitlines(), start=1):
                found = TODO.search(line)
                if found and found.group(1).strip():
                    return str(path.relative_to(root)), number, found.group(1).strip()[:120]
    return None


def find(root: Path, changed: bool) -> List[Start]:
    """Up to three starts, the most useful first."""
    found: List[Start] = []
    if changed:
        found.append(
            (
                t("Look at my uncommitted changes"),
                t("Look at my uncommitted changes. Say what they do and what is still missing."),
            )
        )
    if any((root / name).is_file() for name in TEST_FILES) or (root / "tests").is_dir():
        found.append(
            (
                t("Run the tests and fix the first failure"),
                t("Run the tests. If one fails, fix the first failure and run them again."),
            )
        )
    readme = _read(root / "README.md")
    if readme and not INSTALL_HEADING.search(readme):
        found.append(
            (
                t("Add an install part to the README"),
                t("Add an install section to README.md, based on how this project is set up."),
            )
        )
    todo = _open_todo(root)
    if todo is not None:
        path, number, words = todo
        found.append(
            (
                t("Do the TODO in {path}", path=path),
                t(
                    "Do the open TODO in {path} line {number}: {words}",
                    path=path,
                    number=number,
                    words=words,
                ),
            )
        )
    return found[:MAX_STARTS]
