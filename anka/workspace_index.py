# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The list of a project's files."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import List, Optional, Tuple

from anka.execution.process import GIT

# What lies behind this limit does not exist for the tools, so it has to be generous.
MAX_INDEXED_FILES = 20_000
# Someone may start Anka in their home folder.
MAX_INDEXED_FOLDERS = 5_000
IGNORED = {
    ".git",
    ".anka",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    "venv",
}


class WorkspaceIndex:
    """List project files, preferring what Git knows."""

    def __init__(self, root_path: Path) -> None:
        self.root_path = root_path.resolve()

    def list_files(self, limit: int = 100) -> List[str]:
        """Return at most ``limit`` paths."""
        if limit < 1:
            return []
        return self._index_files()[:limit]

    def every_file(self) -> List[str]:
        """Return all paths, however many, for work that must not miss one."""
        listed = self.git_files()
        return self._walk(None) if listed is None else listed

    def _index_files(self) -> List[str]:
        """Return deterministic repository paths, preferring Git's own index."""
        git_files = self.git_files()
        if git_files is not None:
            return git_files[:MAX_INDEXED_FILES]
        return self._walk(MAX_INDEXED_FILES)

    def _walk(self, limit: Optional[int]) -> List[str]:
        """Look for files, level by level, so that a limit cuts off the deepest ones."""
        found: List[str] = []
        level, visited = [""], 0
        while level:
            deeper: List[str] = []
            for folder in level:
                visited += 1
                if limit is not None and (len(found) >= limit or visited > MAX_INDEXED_FOLDERS):
                    return sorted(found[:limit], key=_files_first)
                try:
                    with os.scandir(self.root_path / folder) as entries:
                        # Systems list them in any order, but a limit should always cut the same.
                        for entry in sorted(entries, key=lambda entry: entry.name):
                            if entry.name.startswith("."):
                                continue
                            path = f"{folder}{entry.name}"
                            if not entry.is_dir():
                                found.append(path)
                            elif not entry.is_symlink() and entry.name not in IGNORED:
                                deeper.append(f"{path}/")
                except OSError:
                    continue
            level = sorted(deeper)
        return sorted(found[:limit], key=_files_first)

    def git_files(self) -> Optional[List[str]]:
        """Return all paths that Git lists, or None without Git."""
        try:
            result = subprocess.run(
                [*GIT, "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
                capture_output=True,
                cwd=self.root_path,
                timeout=2,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if result.returncode != 0:
            return None

        paths = []
        for raw_path in result.stdout.split(b"\0"):
            if not raw_path:
                continue
            try:
                path = raw_path.decode("utf-8")
            except UnicodeDecodeError:
                continue
            # Called around every command, so without a Path for each file.
            if not path.startswith(".") and "/." not in path:
                paths.append(path.rstrip("/"))
        return sorted(paths)


def _files_first(path: str) -> List[Tuple[bool, str]]:
    """Order files before the folders next to them."""
    *folders, name = path.split("/")
    return [*((True, folder) for folder in folders), (False, name)]
