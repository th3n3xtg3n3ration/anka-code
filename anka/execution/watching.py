# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Notice which files of a project were saved, without being told by the system."""

from __future__ import annotations

import os
import re
import stat
import time
from pathlib import Path, PurePosixPath
from typing import Dict, List, Set, Tuple

from anka.execution.workspace_copy import IGNORED_DIRECTORIES, workspace_files

# Looking takes at most about a fortieth of one processor, however large the project is.
IDLE_FACTOR = 40
MIN_PAUSE = 0.3
MAX_PAUSE = 5.0
# A new folder may get its first file unnoticed, so all files are listed now and then.
LIST_SECONDS = 5.0
LIST_FACTOR = 100
# What editors and file managers leave next to a file, often without Git ignoring it.
BY_EDITORS = re.compile(
    r".*~|\.#.*|#.*#|\..*\.sw[a-z]|4913|\.DS_Store|.*___jb_(?:tmp|old)___", re.DOTALL
)
Signature = Tuple[int, int, int]


class ProjectFiles:
    """The files of a project as they were at the last look."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        # How long the last look took, without listing, which has a pace of its own.
        self.seconds = 0.0
        self._paths: List[Tuple[str, str]] = []
        self._folders: Dict[str, int] = {}
        self._list_again = 0.0
        self._list()
        self._seen = self._signatures()

    @property
    def pause(self) -> float:
        """How long to wait before looking again."""
        return min(max(MIN_PAUSE, IDLE_FACTOR * self.seconds), MAX_PAUSE)

    def changed(self) -> Set[str]:
        """Return what was created, saved, or deleted since the last look."""
        if time.monotonic() >= self._list_again or self._folder_times() != self._folders:
            self._list()
        started = time.monotonic()
        now = self._signatures()
        self.seconds = time.monotonic() - started
        changed = self._differences(now)
        if any(PurePosixPath(path).name == ".gitignore" for path in changed):
            self._list()
            now = self._signatures()
            changed = self._differences(now)
        self._seen = now
        return changed

    def _differences(self, now: Dict[str, Signature]) -> Set[str]:
        return {path for path, _ in self._seen.items() ^ now.items()}

    def _signatures(self) -> Dict[str, Signature]:
        found = {}
        for path, place in self._paths:
            try:
                info = os.lstat(place)
            except OSError:
                continue  # Git also lists files that are gone.
            if stat.S_ISREG(info.st_mode):
                # Editors that replace a file may keep its time, but not its number.
                found[path] = (info.st_mtime_ns, info.st_size, info.st_ino)
        return found

    def _list(self) -> None:
        started = time.monotonic()
        # Read before listing: what appears meanwhile leads to another listing.
        times = self._folder_times()
        paths, folders = [], {""}
        for file in workspace_files(self.root):
            path = file.as_posix()
            if IGNORED_DIRECTORIES.isdisjoint(file.parts) and not BY_EDITORS.fullmatch(file.name):
                paths.append((path, os.path.join(self.root, path)))
                folder = path.rpartition("/")[0]
                while folder not in folders:
                    folders.add(folder)
                    folder = folder.rpartition("/")[0]
        self._paths = paths
        self._folders = {folder: times.get(folder, -1) for folder in folders}
        now = time.monotonic()
        self._list_again = now + max(LIST_SECONDS, LIST_FACTOR * (now - started))

    def _folder_times(self) -> Dict[str, int]:
        """Creating, deleting, and renaming files changes the time of their folder."""
        times = {}
        for folder in self._folders:
            try:
                times[folder] = os.stat(os.path.join(self.root, folder)).st_mtime_ns
            except OSError:
                times[folder] = 0
        return times
