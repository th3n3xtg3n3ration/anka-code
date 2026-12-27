# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A standing overview of a project, made from its file names and manifests, with no model.

The file says when it was made and what the project looked like then (a fingerprint of the
file names and sizes). `check` says when the project has changed since. It names files; it
never copies their text, so no secret of a file reaches it.
"""

import hashlib
import json
import os
import re
import time
from collections import Counter
from pathlib import Path
from typing import List, Optional, Tuple

from anka.workspace import atomic_write

OVERVIEW_NAME = "PROJECT-OVERVIEW.md"
MARK = "<!-- made by Anka; fingerprint: "
SKIPPED = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".anka"}
MANIFESTS = ("pyproject.toml", "package.json", "Cargo.toml", "go.mod", "Makefile", "setup.py")
MAX_FILES = 5_000
MAX_LANGUAGES = 6


def _files(root: Path) -> List[Tuple[str, int]]:
    """Regular files as (relative name, size); links and skipped folders are left out."""
    found: List[Tuple[str, int]] = []
    for current, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIPPED and not d.startswith("."))
        for name in sorted(names):
            path = Path(current, name)
            # The overview itself is not part of what it describes.
            if path.is_symlink() or not path.is_file() or path == root / OVERVIEW_NAME:
                continue
            found.append((path.relative_to(root).as_posix(), path.stat().st_size))
            if len(found) >= MAX_FILES:
                return found
    return found


def fingerprint(files: List[Tuple[str, int]]) -> str:
    text = "\n".join(f"{name} {size}" for name, size in sorted(files))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _commands(root: Path) -> List[str]:
    found: List[str] = []
    package = root / "package.json"
    if package.is_file() and not package.is_symlink():
        try:
            scripts = json.loads(package.read_text(encoding="utf-8")).get("scripts", {})
            found += [
                f"npm run {name}" for name in sorted(scripts) if name in {"test", "build", "dev"}
            ]
        except (OSError, ValueError, AttributeError):
            pass
    makefile = root / "Makefile"
    if makefile.is_file() and not makefile.is_symlink():
        try:
            targets = re.findall(r"^([A-Za-z][\w-]*):", makefile.read_text(encoding="utf-8"), re.M)
            found += [f"make {name}" for name in targets if name in {"test", "build", "check"}]
        except (OSError, UnicodeDecodeError):
            pass
    return found


def build(root: Path, now: Optional[float] = None) -> Tuple[str, str]:
    """Return the overview text and its fingerprint."""
    files = _files(root)
    digest = fingerprint(files)
    languages = Counter(Path(name).suffix.lower() for name, _size in files if Path(name).suffix)
    top = sorted({name.split("/")[0] for name, _size in files})
    manifests = [name for name in MANIFESTS if (root / name).is_file()]
    day = time.strftime("%Y-%m-%d", time.localtime(now or time.time()))
    lines = [
        f"{MARK}{digest} -->",
        "# Project overview",
        "",
        f"Made on {day} from {len(files)} files. It names files only; it copies no text from them.",
        "",
        "## Folders and files at the top",
        *[f"- {name}" for name in top[:40]],
        "",
        "## Languages (by file ending)",
        *[f"- {ending}: {count}" for ending, count in languages.most_common(MAX_LANGUAGES)],
        "",
        "## Manifests",
        *([f"- {name}" for name in manifests] or ["- none found"]),
        "",
        "## Commands the project names",
        *([f"- {command}" for command in _commands(root)] or ["- none found"]),
        "",
    ]
    return "\n".join(lines), digest


def status(root: Path) -> str:
    """Say whether the overview file is current, old, missing, or not made by Anka."""
    path = root / OVERVIEW_NAME
    if not path.is_file() or path.is_symlink():
        return "missing"
    head = path.read_text(encoding="utf-8", errors="replace").split("\n", 1)[0]
    if not head.startswith(MARK):
        return "foreign"
    kept = head[len(MARK) :].split(" ", 1)[0]
    return "current" if kept == fingerprint(_files(root)) else "old"


def write(root: Path, text: str) -> Path:
    """Write the overview; a file that Anka did not make is never replaced."""
    path = root / OVERVIEW_NAME
    if path.is_symlink():
        raise ValueError("That name is a link; it is not replaced")
    if path.exists() and status(root) == "foreign":
        raise ValueError("A file with this name is not an overview Anka made")
    atomic_write(path, text.encode("utf-8"))
    return path
