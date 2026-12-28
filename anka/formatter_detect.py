# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The formatter a project names in its own files, when it is installed here.

ruff or black by pyproject.toml, prettier by package.json or a .prettierrc file, gofmt by go.mod,
rustfmt by Cargo.toml, clang-format by a .clang-format file. An .editorconfig names none: it only
sets indentation. Nothing is run here; the console asks once, and the answer is the user's.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

Which = Callable[[str], Optional[str]]

PYTHON = "*.py"
WEB = "*.js,*.jsx,*.ts,*.tsx,*.mjs,*.cjs,*.json,*.css,*.scss,*.md,*.html,*.yml,*.yaml"
C_FAMILY = "*.c,*.h,*.cc,*.cpp,*.cxx,*.hpp,*.hh"


def _has_section(root: Path, name: str) -> bool:
    path = root / "pyproject.toml"
    try:
        return f"[{name}" in path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False


def _prettier_named(root: Path) -> bool:
    if any(
        (root / name).is_file()
        for name in (
            ".prettierrc",
            ".prettierrc.json",
            ".prettierrc.yaml",
            ".prettierrc.yml",
            ".prettierrc.js",
            ".prettierrc.cjs",
            ".prettierrc.mjs",
            ".prettierrc.toml",
        )
    ):
        return True
    try:
        data = json.loads((root / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return False
    if not isinstance(data, dict):
        return False
    deps = {**(data.get("dependencies") or {}), **(data.get("devDependencies") or {})}
    return "prettier" in data or "prettier" in deps


def candidates(root: Path) -> Dict[str, Tuple[str, str]]:
    """Every formatter the project names: name -> (file patterns, command)."""
    found: Dict[str, Tuple[str, str]] = {}
    if _has_section(root, "tool.ruff"):
        found["ruff"] = (PYTHON, "ruff format")
    elif _has_section(root, "tool.black"):
        found["black"] = (PYTHON, "black")
    if _prettier_named(root):
        found["prettier"] = (WEB, "prettier --write")
    if (root / "go.mod").is_file():
        found["gofmt"] = ("*.go", "gofmt -w")
    if (root / "Cargo.toml").is_file():
        found["rustfmt"] = ("*.rs", "rustfmt")
    if (root / ".clang-format").is_file():
        found["clang-format"] = (C_FAMILY, "clang-format -i")
    return found


def find(root: Path, which: Which = shutil.which) -> Optional[Tuple[str, Dict[str, str]]]:
    """The first named formatter that is installed: its name, and the formatters setting it means."""
    for name, (patterns, command) in candidates(root).items():
        if which(command.split()[0]):
            return name, {patterns: command}
    return None
