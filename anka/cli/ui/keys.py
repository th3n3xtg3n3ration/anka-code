# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Single key presses while no prompt is on screen."""

from __future__ import annotations

import asyncio
import os
import sys
from typing import Any, List, Optional

ENTER = "\n"


class Keys:
    """Read keys without waiting for Enter; Ctrl+C still interrupts."""

    def __init__(self) -> None:
        self._pressed: asyncio.Queue[str] = asyncio.Queue()
        self._terminal: Optional[List[Any]] = None

    @property
    def available(self) -> bool:
        """Whether somebody can press keys: not in a pipe, and not in the background."""
        try:
            return (
                os.name == "posix"
                and sys.stdin.isatty()
                and sys.stdout.isatty()
                and os.tcgetpgrp(sys.stdin.fileno()) == os.getpgrp()
            )
        except (OSError, ValueError):
            return False

    def start(self) -> None:
        if self._terminal is not None or not self.available:
            return
        import termios
        import tty

        self._terminal = termios.tcgetattr(sys.stdin.fileno())
        tty.setcbreak(sys.stdin.fileno())
        asyncio.get_running_loop().add_reader(sys.stdin.fileno(), self._read)

    def stop(self) -> None:
        """Leave the terminal as it was, for a menu or the shell."""
        if self._terminal is None:
            return
        import termios

        asyncio.get_running_loop().remove_reader(sys.stdin.fileno())
        before, self._terminal = self._terminal, None
        try:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, before)
        except termios.error:
            pass  # The window was closed.

    def _read(self) -> None:
        try:
            data = os.read(sys.stdin.fileno(), 1024)
        except OSError:
            data = b""
        if not data:
            self.stop()
        for char in data.decode("utf-8", errors="replace").replace("\r", ENTER):
            self._pressed.put_nowait(char)

    def forget(self) -> None:
        """Drop earlier keys: they cannot be an answer to what is shown only now."""
        while not self._pressed.empty():
            self._pressed.get_nowait()

    async def next(self) -> str:
        return await self._pressed.get()
