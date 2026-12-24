"""The list of a project's files."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import List, Optional

MAX_INDEXED_FILES = 2_000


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
        listed = self._git_files()
        return self._walk(None) if listed is None else listed

    def _index_files(self) -> List[str]:
        """Return deterministic repository paths, preferring Git's own index."""
        git_files = self._git_files()
        if git_files is not None:
            return git_files[:MAX_INDEXED_FILES]
        return self._walk(MAX_INDEXED_FILES)

    def _walk(self, limit: Optional[int]) -> List[str]:
        """Look for files; with a limit, only near the top."""
        ignored = {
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
        file_list: List[str] = []
        try:
            for root, dirs, files in os.walk(self.root_path):
                dirs[:] = sorted(
                    directory
                    for directory in dirs
                    if directory not in ignored and not directory.startswith(".")
                )
                rel_root = Path(root).relative_to(self.root_path)
                if limit is not None and len(rel_root.parts) > 3:
                    dirs.clear()
                    continue

                for filename in sorted(files):
                    if filename.startswith("."):
                        continue
                    path = rel_root / filename if rel_root.parts else Path(filename)
                    file_list.append(path.as_posix())
                    if len(file_list) == limit:
                        return file_list
        except OSError:
            return file_list

        return file_list

    def _git_files(self) -> Optional[List[str]]:
        try:
            result = subprocess.run(
                ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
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
            parts = Path(path).parts
            if not any(part.startswith(".") for part in parts):
                paths.append(Path(path).as_posix())
        return sorted(paths)
