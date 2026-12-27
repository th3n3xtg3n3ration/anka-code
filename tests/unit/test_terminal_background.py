# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The one question to the terminal about its background, against a real pseudo terminal."""

import os
import select
import sys
import threading
import time

import pytest

from anka.cli import terminal_background as tb

pty = pytest.importorskip("pty")  # Windows has none.


def test_parse_reads_dark_and_light_and_nothing_usable():
    assert tb.parse(b"\x1b]11;rgb:1e1e/1e1e/2e2e\x07") == "dark"
    assert tb.parse(b"\x1b]11;rgb:ffff/ffff/fafa\x1b\\") == "light"
    assert tb.parse(b"\x1b[?62;c") == ""
    assert tb.parse(b"garbage") == ""


def test_typed_keys_are_kept_apart_from_the_answers():
    typed = b"ab\x1b]11;rgb:0000/0000/0000\x07cd\x1b[?62;c"
    assert tb._without_replies(typed) == b"abcd"


@pytest.mark.parametrize(
    "answer, expected",
    [
        (b"\x1b]11;rgb:0000/0000/0000\x07\x1b[?62c", "dark"),
        (b"\x1b]11;rgb:ffff/ffff/ffff\x1b\\\x1b[?62c", "light"),
        (b"\x1b[?62c", ""),  # A terminal that does not know OSC 11 answers only DA.
        (b"\x1b]11;nonsense\x07\x1b[?62c", ""),
    ],
)
def test_the_answer_comes_back_and_typed_keys_are_kept(monkeypatch, answer, expected):
    master, slave = pty.openpty()
    stdin = os.fdopen(os.dup(slave), "rb", buffering=0)
    stdout = os.fdopen(os.dup(slave), "wb", buffering=0)
    monkeypatch.setattr(sys, "stdin", _Tty(stdin))
    monkeypatch.setattr(sys, "stdout", _Tty(stdout))
    monkeypatch.setenv("TERM", "xterm-256color")
    seen = bytearray()

    def far_side():
        os.write(master, b"x")  # A key typed while the terminal answers.
        deadline = time.monotonic() + 3
        while b"\x1b[c" not in seen and time.monotonic() < deadline:
            ready, _, _ = select.select([master], [], [], 0.1)
            if ready:
                seen.extend(os.read(master, 64))
        os.write(master, answer)

    threading.Thread(target=far_side, daemon=True).start()
    got, typed = tb.ask(wait=1.0)
    assert got == expected
    assert b"x" in typed
    os.close(master)
    os.close(slave)


def test_nothing_is_asked_without_a_real_terminal(monkeypatch):
    monkeypatch.setenv("TERM", "dumb")
    assert tb.usable() is False
    monkeypatch.setenv("TERM", "xterm")
    monkeypatch.setattr(sys, "stdin", _Tty(None, tty=False))
    assert tb.usable() is False


def test_a_terminal_far_away_is_not_asked(monkeypatch):
    """Its answer could come late and land in the input box."""
    for side in ("stdin", "stdout"):
        monkeypatch.setattr(sys, side, _Tty(None, tty=True))
    monkeypatch.setenv("TERM", "xterm")
    for name in ("SSH_TTY", "SSH_CONNECTION"):
        monkeypatch.delenv(name, raising=False)
    assert tb.usable() is True
    monkeypatch.setenv("SSH_TTY", "/dev/pts/1")
    assert tb.usable() is False


def test_a_silent_terminal_costs_at_most_the_wait(monkeypatch):
    master, slave = pty.openpty()
    stdin = os.fdopen(os.dup(slave), "rb", buffering=0)
    stdout = os.fdopen(os.dup(slave), "wb", buffering=0)
    monkeypatch.setattr(sys, "stdin", _Tty(stdin))
    monkeypatch.setattr(sys, "stdout", _Tty(stdout))
    monkeypatch.setenv("TERM", "xterm")
    started = time.monotonic()
    got, typed = tb.ask(wait=0.15)
    assert got == "" and typed == b""
    assert time.monotonic() - started < 1.0
    os.close(master)
    os.close(slave)


class _Tty:
    def __init__(self, stream, tty=True):
        self._stream = stream
        self._tty = tty

    def fileno(self):
        return self._stream.fileno()

    def isatty(self):
        return self._tty
