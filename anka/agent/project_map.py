# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A map of the project for people: its folders and the definitions in them, kept with its commit.

The map is drawn from the same index and code map the model uses, so it names only files the
model may see. A saved map says which commit it was drawn at; when HEAD has moved since, it is
out of date, and the number of commits says how far.
"""

import hashlib
import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from anka.agent.symbols import CodeMap
from anka.private_files import is_private, patterns_for
from anka.workspace import atomic_write, config_root
from anka.workspace_index import WorkspaceIndex

MAX_MAP_LINES = 200  # Lines of a map; the rest of the folders are counted, not listed.
MAX_FOLDER_LINES = 12  # Definitions shown for one folder.
TOP = "(top level)"


def _git(root: Path, *args: str) -> str:
    try:
        done = subprocess.run(
            ["git", *args], cwd=root, capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def head_commit(root: Path) -> str:
    """The short commit HEAD points at, or "" without a commit."""
    return _git(root, "rev-parse", "--short", "HEAD")


def commits_since(root: Path, saved: str) -> Optional[int]:
    """How many commits HEAD is past the saved one; None when the saved commit is not known."""
    if not saved:
        return None
    count = _git(root, "rev-list", "--count", f"{saved}..HEAD")
    return int(count) if count.isdigit() else None


def visible_files(root: Path) -> List[str]:
    patterns = patterns_for(root)
    return sorted(
        item for item in WorkspaceIndex(root).every_file() if not is_private(item, patterns)
    )


def draw(root: Path) -> Tuple[List[str], int]:
    """The map as lines, and how many folders did not fit. A folder line ends in its file count."""
    by_folder: Dict[str, List[str]] = defaultdict(list)
    for relative in visible_files(root):
        by_folder[relative.rpartition("/")[0] or TOP].append(relative)
    code = CodeMap(root)
    lines: List[str] = []
    shown = 0
    for folder in sorted(by_folder, key=lambda item: (item != TOP, item)):
        if len(lines) >= MAX_MAP_LINES:
            break
        members = by_folder[folder]
        lines.append(
            f"{folder}/  ({len(members)})" if folder != TOP else f"{TOP}  ({len(members)})"
        )
        shown += 1
        if folder == TOP:  # Each file with what it defines; a folder ranks its definitions.
            defined = [line for item in members for line in [item, *code.outline(item)]]
        else:
            defined = code.overview(folder, members)
        lines += defined[:MAX_FOLDER_LINES]
        if len(defined) > MAX_FOLDER_LINES:
            lines.append(f"  [{len(defined) - MAX_FOLDER_LINES} more]")
    return lines, len(by_folder) - shown


def _store(root: Path) -> Path:
    key = hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()[:16]
    return config_root() / "maps" / f"{key}.json"


def save(root: Path, lines: Sequence[str], commit: str) -> None:
    """Keep the map with the commit it was drawn at, in the user's own state folder."""
    store = _store(root)
    store.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps({"commit": commit, "lines": list(lines)}, indent=2).encode("utf-8")
    atomic_write(store, data)


def load(root: Path) -> Optional[Dict[str, object]]:
    store = _store(root)
    if not store.is_file():
        return None
    try:
        data = json.loads(store.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None  # A damaged file is not a map; a new one replaces it.
    if not isinstance(data, dict) or not isinstance(data.get("lines"), list):
        return None
    return data


HEADING = re.compile(r"^(.+?)  \((\d+)\)$")


def entries(lines: Sequence[str]) -> List[Dict[str, object]]:
    """The map as rows for a table or a drawing: each folder with its files and what they define."""
    rows: List[Dict[str, object]] = []
    for line in lines:
        heading = HEADING.match(line)
        if heading and not line.startswith(" "):
            name = heading.group(1).rstrip("/")
            rows.append(
                {"name": name, "top": name == TOP, "files": int(heading.group(2)), "items": 0}
            )
        elif rows and line.strip() and not line.strip().startswith("["):
            rows[-1]["items"] = int(rows[-1]["items"]) + 1  # type: ignore[operator]
    return rows
