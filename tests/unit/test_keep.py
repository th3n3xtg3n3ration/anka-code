# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Keeping a console: real pseudo terminals, a real Unix socket, and a client killed with SIGKILL.

The console inside is a small script that answers lines, so no model is asked. macOS and Linux only.
"""

import os
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

from anka.cli import keep

pty = pytest.importorskip(
    "pty", reason="Windows has no pseudo terminals of this kind", exc_type=ImportError
)

pytestmark = pytest.mark.skipif(
    not keep.supported(), reason="keeping a console is for macOS and Linux"
)

FAKE_CONSOLE = """
import sys
print("ready", flush=True)
for line in sys.stdin:
    line = line.strip()
    if line == "quit":
        break
    print("answer:", line, flush=True)
print("bye", flush=True)
"""
ATTACH = "import sys; from anka.cli.keep import attach; print(attach(sys.argv[1], 0, 1))"


@pytest.fixture
def home(monkeypatch):
    # A short folder: a socket path on macOS is limited to about 104 bytes.
    short = tempfile.mkdtemp(prefix="ak", dir="/tmp")
    monkeypatch.setenv("ANKA_CONFIG_DIR", short)
    project = Path(short) / "p"
    project.mkdir()
    script = Path(short) / "console.py"
    script.write_text(FAKE_CONSOLE, encoding="utf-8")
    yield project, [sys.executable, "-u", str(script)]
    shutil.rmtree(short, ignore_errors=True)


def read_until(fd, *texts, timeout=15.0):
    """Read the terminal until one of the texts shows up; returns everything read."""
    seen = b""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        ready, _, _ = select.select([fd], [], [], 0.2)
        if ready:
            try:
                seen += os.read(fd, 4096)
            except OSError:
                break
        if any(text.encode() in seen for text in texts):
            return seen.decode("utf-8", "replace")
    raise AssertionError(f"none of {texts!r} in {seen!r}")


def client(name, slave):
    return subprocess.Popen(
        [sys.executable, "-c", ATTACH, name],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
        env=dict(os.environ),
    )


def owner(name, project, command):
    result = {}

    def run():
        result["code"] = keep.serve(name, project, command=command)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    end = time.monotonic() + 15
    while name not in keep.names() and time.monotonic() < end:
        select.select([], [], [], 0.05)  # A short wait for the owner's socket, not a fixed sleep.
    return thread, result


def _stop(name, thread):
    """End the console from a terminal that types quit; keep reading what it prints, as a terminal does."""
    master, slave = pty.openpty()
    last = client(name, slave)
    os.close(slave)
    text = read_until(master, "ready", "Take over?")
    if "Take over?" in text:
        os.write(master, b"y\r")
        read_until(master, "ready")
    os.write(master, b"quit\r")
    end = time.monotonic() + 15
    while last.poll() is None and time.monotonic() < end:
        ready, _, _ = select.select([master], [], [], 0.2)
        if ready:
            try:
                os.read(master, 4096)
            except OSError:
                break
    last.wait(timeout=15)
    os.close(master)
    thread.join(timeout=15)


def test_the_answer_is_there_after_the_client_is_killed_and_attached_again(home):
    project, command = home
    thread, result = owner("t-one", project, command)
    try:
        master_a, slave_a = pty.openpty()
        first = client("t-one", slave_a)
        os.close(slave_a)
        read_until(master_a, "ready")
        os.write(master_a, b"hello there\r")
        read_until(master_a, "answer: hello there")
        os.kill(first.pid, signal.SIGKILL)  # The terminal is gone without a word.
        first.wait(timeout=10)
        os.close(master_a)
        assert thread.is_alive(), "the console must go on after its client is killed"

        master_b, slave_b = pty.openpty()
        second = client("t-one", slave_b)
        os.close(slave_b)
        seen = read_until(master_b, "answer: hello there")
        assert "ready" in seen
        os.write(master_b, b"\x1d")  # Ctrl+]: detach on purpose.
        assert second.wait(timeout=10) == 0
        os.close(master_b)
    finally:
        if thread.is_alive():
            _stop("t-one", thread)
    assert result.get("code") == 0


def test_a_second_terminal_is_told_and_can_keep_the_first_one(home):
    project, command = home
    thread, _ = owner("t-two", project, command)
    try:
        master_a, slave_a = pty.openpty()
        first = client("t-two", slave_a)
        os.close(slave_a)
        read_until(master_a, "ready")
        master_b, slave_b = pty.openpty()
        second = client("t-two", slave_b)
        os.close(slave_b)
        read_until(master_b, "Take over?")
        os.write(master_b, b"n\r")  # Not now: the first terminal keeps the console.
        second.wait(timeout=10)
        os.write(master_a, b"still here\r")
        read_until(master_a, "answer: still here")
        first.kill()
        first.wait(timeout=10)
        os.close(master_a)
        os.close(master_b)
    finally:
        if thread.is_alive():
            _stop("t-two", thread)


def test_a_second_terminal_can_take_the_console_over(home):
    project, command = home
    thread, _ = owner("t-three", project, command)
    try:
        master_a, slave_a = pty.openpty()
        first = client("t-three", slave_a)
        os.close(slave_a)
        read_until(master_a, "ready")
        master_b, slave_b = pty.openpty()
        second = client("t-three", slave_b)
        os.close(slave_b)
        read_until(master_b, "Take over?")
        os.write(master_b, b"y\r")
        read_until(master_b, "ready")  # The new terminal gets what the console printed.
        read_until(master_a, "took the console over")
        first.wait(timeout=10)
        os.write(master_b, b"\x1d")
        second.wait(timeout=10)
        os.close(master_a)
        os.close(master_b)
    finally:
        if thread.is_alive():
            _stop("t-three", thread)


def test_the_socket_folder_is_only_for_its_owner(home):
    assert keep.folder().stat().st_mode & 0o777 == 0o700


def test_a_peer_is_known_by_its_user_id(home):
    a, b = socket.socketpair()
    try:
        assert keep.peer_uid(a) == os.getuid()
    finally:
        a.close()
        b.close()


def test_a_stale_socket_is_removed_when_nobody_answers(home):
    path = keep.socket_path("stale")
    dead = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    dead.bind(str(path))
    dead.close()  # A socket file with no process behind it.
    assert not keep._alive(path)
    assert not path.exists()
    assert keep.names() == []


def test_a_busy_socket_is_not_removed(home, monkeypatch):
    path = keep.socket_path("busy")
    path.write_bytes(b"")  # A file where a socket should be: not refused, so it stays.

    def slow(*args, **kwargs):
        raise socket.timeout("slow")

    monkeypatch.setattr(socket.socket, "connect", slow)
    assert keep._alive(path) is True
    assert path.exists()


@pytest.mark.parametrize("name", ["", "../x", "Main", "a" * 17, "a b"])
def test_a_bad_name_is_refused(home, name):
    with pytest.raises(keep.KeepError):
        keep.socket_path(name)


def test_a_socket_path_that_is_too_long_is_refused(home, monkeypatch, tmp_path):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / ("x" * 120)))
    with pytest.raises(keep.KeepError):
        keep.socket_path("main")


def test_listing_says_so_when_nothing_is_kept(home):
    assert "No console is kept" in keep.listing()


def test_a_socket_that_is_not_ours_is_not_accepted(home):
    # The owner runs in this process, so its peer check is switched to another user id for a while.
    project, command = home
    real = keep.peer_uid
    keep.peer_uid = lambda conn: os.getuid() + 1
    try:
        thread, _ = owner("t-four", project, command)
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        probe.connect(str(keep.socket_path("t-four")))
        probe.settimeout(5)
        assert probe.recv(16) == b""  # Closed at once: nothing is sent to it.
        probe.close()
    finally:
        keep.peer_uid = real
    _stop("t-four", thread)


def test_windows_is_told_in_a_sentence(monkeypatch, home):
    monkeypatch.setattr(keep, "supported", lambda: False)
    with pytest.raises(keep.KeepError) as error:
        keep.attach("main")
    assert "not on Windows yet" in str(error.value)
