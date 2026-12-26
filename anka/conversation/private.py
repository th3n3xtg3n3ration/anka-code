# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A private conversation keeps nothing on this computer once it ends.

Its session file, its kept results and the copies that undo needs are written into one folder in
the system's temporary area. The folder is removed when the conversation ends, when the console
exits, and, after a crash, by the next start of a console whose owner is no longer running.
"""

from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

PREFIX = "anka-private-"
OWNER = "owner.pid"
# A folder this young may still be starting up: its owner file may not be written yet.
YOUNG_SECONDS = 60
# Where no check of a process is possible (Windows), a folder this old is taken as left behind.
OLD_SECONDS = 2 * 24 * 3600


class PrivateFolder:
    """The folder of one private conversation; ``end`` removes it, and so does exit."""

    def __init__(self) -> None:
        self.folder = Path(tempfile.mkdtemp(prefix=PREFIX))
        (self.folder / OWNER).write_text(str(os.getpid()), encoding="ascii")
        atexit.register(self.end)

    def end(self) -> None:
        """Remove the folder with everything in it; a second call does nothing."""
        atexit.unregister(self.end)
        remove(self.folder)


def remove(folder: Path) -> None:
    """Delete a private folder. Only folders of this kind in the temporary area are touched."""
    if not folder.name.startswith(PREFIX) or folder.is_symlink():
        return
    if folder.parent.resolve() != Path(tempfile.gettempdir()).resolve():
        return
    shutil.rmtree(folder, ignore_errors=True)


def clear_stale() -> int:
    """Remove the private folders that a console left behind; return how many went."""
    removed = 0
    for folder in Path(tempfile.gettempdir()).glob(f"{PREFIX}*"):
        if folder.is_symlink() or not folder.is_dir() or _owner_running(folder):
            continue
        remove(folder)
        removed += 1
    return removed


def _owner_running(folder: Path) -> bool:
    """Whether the console that made the folder may still be running; when unsure, yes."""
    try:
        age = time.time() - folder.stat().st_mtime
    except OSError:
        return False
    try:
        pid = int((folder / OWNER).read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return age < YOUNG_SECONDS  # Still being made, or not one of ours to judge.
    if pid == os.getpid():
        return True
    if sys.platform == "win32":  # os.kill would end the process there: no check is made.
        return age < OLD_SECONDS
    try:
        os.kill(pid, 0)  # Signal 0 only asks whether the process is there.
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True
