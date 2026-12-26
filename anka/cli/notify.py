# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Ask for the user's attention: the terminal's bell, or a notification on the desktop."""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable, List, Optional

from anka.cli.language import t

# A turn that took longer than this is worth a look when it ends.
LONG_TURN_SECONDS = 30.0
TOOL_SECONDS = 5.0
MAX_NAME_CHARS = 40
# Arguments, not source text: nothing in them is read as AppleScript.
APPLESCRIPT = (
    "on run argv",
    "display notification (item 1 of argv) with title (item 2 of argv)",
    "end run",
)


def folder_name(root: Path) -> str:
    """The only thing of a project that a notification shows, without odd characters.

    A folder can be called anything, and notification programs read markup.
    """
    kept = "".join(char if char.isalnum() or char in "._" else " " for char in root.name)
    return " ".join(kept.split())[:MAX_NAME_CHARS]


def _start(command: List[str]) -> None:
    """Run a notification program beside the work; it must not hold anything up."""

    def run() -> None:
        try:
            subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=TOOL_SECONDS,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass

    threading.Thread(target=run, daemon=True).start()


class Notifier:
    """Ring or show a notification, but only where a person sits at a terminal."""

    def __init__(
        self,
        how: str,
        root: Path,
        ring: Callable[[], None],
        start: Callable[[List[str]], None] = _start,
    ) -> None:
        self.how = how
        self.root = root.resolve()
        self.ring = ring
        self.start = start

    def needs_you(self) -> None:
        """Anka waits for an approval or an answer."""
        self._tell(t("Anka needs you"))

    def turn_ended(self, seconds: float) -> None:
        if seconds > LONG_TURN_SECONDS:
            self._tell(t("Anka is done"))

    def _tell(self, text: str) -> None:
        # Output that goes into a file or a pipe has nobody in front of it.
        if self.how == "off" or not sys.stdout.isatty():
            return
        name = folder_name(self.root)
        command = self._desktop(f"{text} · {name}" if name else text)
        if self.how == "desktop" and command:
            self.start(command)
        else:  # Also where there is no program for the desktop.
            self.ring()

    def _desktop(self, text: str) -> Optional[List[str]]:
        if sys.platform == "darwin":
            tool = self._tool("osascript")
            script = [part for line in APPLESCRIPT for part in ("-e", line)]
            return [tool, *script, text, "Anka"] if tool else None
        tool = self._tool("notify-send") if sys.platform.startswith("linux") else None
        return [tool, "--app-name=Anka", "--", "Anka", text] if tool else None

    def _tool(self, name: str) -> Optional[str]:
        found = shutil.which(name)
        if not found:
            return None
        path = Path(found).resolve()
        # With "." in the search path a project could bring this program itself.
        return None if self.root in path.parents else str(path)
