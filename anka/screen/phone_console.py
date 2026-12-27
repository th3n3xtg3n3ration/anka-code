# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The phone page as a program of this console (`/phone`, or a plain sentence).

It is the same PhoneServer and the same PhoneTerminal as `anka phone` (anka/screen/phone.py), with
the same rules: answers and writing stay off until the user switches them on, a company rule in
force keeps them off, and a tunnel is never started from here. The only difference is who types
the answers: the console asks each question itself (shell.py `_phone_watch`) and gives the
terminal its `y phone` / `n phone` line. Nothing is typed into another terminal.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Callable, List, Tuple

from anka.screen.phone import _T, PhoneServer, PhoneTerminal

# A question the terminal would show: (word, key, text), as PhoneTerminal._waiting gives it.
Question = Tuple[str, object, str]


class ConsolePhone:
    """A program the console lists with `/programs`; it ends with the console or `/phone stop`."""

    restarting = False  # Programs.running reads it; the page is never restarted.

    def __init__(
        self,
        workspace: Path,
        host: str,
        *,
        write: bool,
        echo: Callable[[str], None],
        test_loopback: bool = False,
    ) -> None:
        self._echo = echo
        self.number = 0
        self.started = time.monotonic()
        self.server = PhoneServer(workspace, host, 0, test_loopback=test_loopback, announce=echo)
        self.terminal = PhoneTerminal(self.server, echo)
        self.command = "phone page " + self.server.url()
        self._asked: set = set()
        self._shown_code = ""
        self._closed = False
        self._thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.25},
            name="anka-console-phone",
            daemon=True,
        )
        self._thread.start()
        echo(_T("terminal_started", url=self.server.url()))
        self._show_code()
        echo(_T("terminal_plain"))
        if write:
            self.terminal.handle("writing on")

    def _show_code(self) -> None:
        code = self.server.pairing.code
        if code and code != self._shown_code:
            self._shown_code = code
            self._echo(_T("terminal_code", code=code))

    @property
    def running(self) -> bool:
        return not self._closed

    def tick(self) -> None:
        """Show a new code when the old one ended, and say how a code ended, once."""
        pairing = self.server.pairing
        pairing.lapse()
        notice, pairing.notice = pairing.notice, ""
        if notice == "ended":
            self._echo(_T("terminal_ended", tries=pairing.max_wrong))
        elif notice == "expired":
            self._echo(_T("terminal_expired"))
        self._show_code()

    def questions(self) -> List[Question]:
        """The questions that wait for y or n and that the console has not asked yet."""
        return [item for item in self.terminal._waiting() if (item[0], item[1]) not in self._asked]

    def asked(self, word: str, key: Any) -> None:
        self._asked.add((word, key))

    def answer(self, word: str, yes: bool) -> None:
        """Gives the terminal's answer: `y phone`, `n guest 1`."""
        self.terminal.handle(f"{'y' if yes else 'n'} {word}")

    async def stop(self) -> None:
        self.kill()

    def kill(self) -> None:
        """Ends the page as `anka phone` ends when quit: guests, server and the device go."""
        if self._closed:
            return
        self._closed = True
        self.server.guests.clear()
        self.server.shutdown()
        self.server.server_close()
        self.server.forget()
        self._thread.join(timeout=5)
        self._echo(_T("terminal_stopped"))
