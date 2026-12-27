# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Asks the terminal for its background color once, before the console draws anything.

The question is OSC 11, followed by a primary device attributes request. A terminal that does
not know OSC 11 still answers the second one at once, so nobody waits for the full time. Only
the terminal's own answer is read; keys typed meanwhile are handed back to the console.
"""

from __future__ import annotations

import os
import re
import select
import sys
import time
from typing import List, Optional, Tuple

WAIT_SECONDS = 0.15
QUERY = b"\x1b]11;?\x1b\\\x1b[c"
COLOR = re.compile(
    rb"\x1b\]11;rgb:([0-9a-fA-F]{1,4})/([0-9a-fA-F]{1,4})/([0-9a-fA-F]{1,4})(?:\x07|\x1b\\)"
)
DEVICE = re.compile(rb"\x1b\[\?[0-9;]*c")


def usable() -> bool:
    """Only a real terminal on both sides, not the old Windows console, and not TERM=dumb."""
    term = os.environ.get("TERM", "")
    if os.name != "posix" or term in ("", "dumb"):
        return False
    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        return False  # An answer from far away can come after the wait and look like typed keys.
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except (OSError, ValueError):
        return False


def parse(reply: bytes) -> str:
    """ "dark" or "light" from an OSC 11 answer; "" when it says nothing usable."""
    match = COLOR.search(reply)
    if match is None:
        return ""
    channels = []
    for part in match.groups():
        number = int(part, 16)
        channels.append(number / (16 ** len(part) - 1))
    brightness = 0.299 * channels[0] + 0.587 * channels[1] + 0.114 * channels[2]
    return "light" if brightness >= 0.5 else "dark"


def _without_replies(data: bytes) -> bytes:
    """What was typed: the bytes that are not the terminal's answers."""
    kept = data
    for pattern in (COLOR, DEVICE):
        kept = pattern.sub(b"", kept)
    return kept


def ask(wait: float = WAIT_SECONDS) -> Tuple[str, bytes]:
    """The background ("dark", "light" or "") and the keys typed while the terminal answered."""
    if not usable():
        return "", b""
    fd = sys.stdin.fileno()
    import termios  # Not on Windows; usable() has ruled that out.

    saved = termios.tcgetattr(fd)
    data = b""
    try:
        mode = termios.tcgetattr(fd)
        mode[3] &= ~(termios.ICANON | termios.ECHO)  # Byte by byte, nothing echoed.
        mode[6][termios.VMIN] = 1
        mode[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW, mode)
        os.write(sys.stdout.fileno(), QUERY)
        deadline = time.monotonic() + wait
        while not DEVICE.search(_answers_only(data)):
            left = deadline - time.monotonic()
            if left <= 0:
                break
            ready, _, _ = select.select([fd], [], [], left)
            if not ready:
                break
            # One byte at a time: nothing after the answer is read, so nothing is swallowed.
            chunk = os.read(fd, 1)
            if not chunk:
                break
            data += chunk
    except (OSError, ValueError, termios.error):
        return "", _without_replies(data)
    finally:
        termios.tcsetattr(
            fd, termios.TCSANOW, saved
        )  # Not TCSADRAIN: it waits for an unread answer.
    return parse(_answers_only(data)), _without_replies(data)


def _answers_only(data: bytes) -> bytes:
    found = [match.group(0) for match in COLOR.finditer(data)]
    found += [match.group(0) for match in DEVICE.finditer(data)]
    return b"".join(found)


def keys_for_the_console(typed: bytes) -> List[object]:
    """The typed bytes as key presses, for the console's input to read first."""
    from prompt_toolkit.input.vt100_parser import Vt100Parser

    presses: List[object] = []
    parser = Vt100Parser(presses.append)
    parser.feed(typed.decode("utf-8", errors="replace"))
    parser.flush()
    return presses


def give_back(typed: bytes) -> None:
    """Hand typed keys to the console, so that they are not lost."""
    if not typed:
        return
    from prompt_toolkit.application.current import get_app_session
    from prompt_toolkit.input.typeahead import store_typeahead

    store_typeahead(get_app_session().input, keys_for_the_console(typed))  # type: ignore[arg-type]


def background_of_terminal() -> Optional[str]:
    """Ask once and give back what was typed; the answer, or None when there is none."""
    answer, typed = ask()
    give_back(typed)
    return answer or None
