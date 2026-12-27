# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Keep the console running when the terminal closes: `anka keep` and `anka attach`.

A small process, started in its own session, owns a pseudo terminal in which the console runs. It
listens on a Unix socket in a folder only the user can open, and checks the user id of whoever
connects. Closing the terminal or losing the connection only detaches: the console goes on, and a
question waits until someone attaches again. Ctrl+] detaches on purpose. Nothing listens on the
network. macOS and Linux only, with the standard library.
"""

from __future__ import annotations

import os
import re
import select
import socket
import struct
import subprocess
import sys
import time
from collections import deque
from pathlib import Path
from typing import Deque, List, Optional, Sequence, Tuple

from anka.cli.language import t
from anka.workspace import config_root

NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,15}")
DETACH = b"\x1d"  # Ctrl+] : detach on purpose.
MAX_BUFFER = 256 * 1024  # The output kept for the next attach, at most.
MAX_FRAME = 64 * 1024
START_SECONDS = 10.0
FRAME = struct.Struct(">cI")
# Frames on the socket. The first one from a connection says what it is for: HELLO with A (attach) or P (ping).
HELLO, PING = b"H", b"P"
OUT, IN, WIN, BUSY, YES, NO, KICK, END = b"O", b"I", b"W", b"B", b"Y", b"N", b"K", b"E"
SOL_LOCAL, LOCAL_PEERCRED = 0, 0x001  # macOS: the user of the other end of the socket.
YES_ANSWERS = (b"y", b"yes", b"e", b"evet")  # Yes, in English and Turkish.
SOCKET_LIMIT = 100  # A Unix socket path is at most about 104 bytes on macOS.


class KeepError(RuntimeError):
    """A plain reason why the console cannot be kept or attached now."""


def supported() -> bool:
    return sys.platform.startswith(("darwin", "linux"))


def folder() -> Path:
    path = config_root() / "keep"
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path, 0o700)
    return path


def socket_path(name: str) -> Path:
    if not NAME.fullmatch(name or ""):
        raise KeepError(
            t("A kept console is named with 1 to 16 letters, digits or dashes, such as main")
        )
    path = folder() / f"{name}.sock"
    if len(str(path)) > SOCKET_LIMIT:
        raise KeepError(
            t(
                "The folder of the settings is too long for a socket here. Use a shorter ANKA_CONFIG_DIR."
            )
        )
    return path


def _alive(path: Path) -> bool:
    """Whether something listens on the socket. A ping takes no place from a terminal."""
    if not path.exists():
        return False
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        probe.settimeout(1)
        probe.connect(str(path))
        probe.sendall(FRAME.pack(HELLO, len(PING)) + PING)
        return True
    except ConnectionRefusedError:
        path.unlink(missing_ok=True)  # Nobody listens on it any more: a stale socket.
        return False
    except OSError:
        return True  # Busy or slow, not gone: the socket stays.
    finally:
        probe.close()


def names() -> List[str]:
    """The kept consoles that answer now. Stale sockets are removed on the way."""
    if not supported():
        return []
    return sorted(path.stem for path in folder().glob("*.sock") if _alive(path))


def peer_uid(conn: socket.socket) -> Optional[int]:
    """The user id of the process at the other end, or None when this system cannot tell."""
    if sys.platform.startswith("linux"):
        raw = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        return struct.unpack("3i", raw)[1]
    if sys.platform == "darwin":
        raw = conn.getsockopt(SOL_LOCAL, LOCAL_PEERCRED, 76)  # struct xucred: version, then uid
        return struct.unpack("II", raw[:8])[1]
    return None


class Link:
    """One connection with its frames: whole frames only, never a half one."""

    def __init__(self, conn: socket.socket) -> None:
        self.conn = conn
        self.inbox = bytearray()

    def send(self, kind: bytes, payload: bytes = b"") -> None:
        self.conn.settimeout(2)  # A terminal that does not read is dropped, not waited for.
        self.conn.sendall(FRAME.pack(kind, len(payload)) + payload)

    def read(self) -> Optional[List[Tuple[bytes, bytes]]]:
        """The frames that arrived; None when the other end has gone."""
        data = self.conn.recv(65536)
        if not data:
            return None
        self.inbox += data
        frames = []
        while len(self.inbox) >= FRAME.size:
            kind, size = FRAME.unpack(bytes(self.inbox[: FRAME.size]))
            if size > MAX_FRAME:
                raise KeepError(t("A message is too large."))
            if len(self.inbox) < FRAME.size + size:
                break
            frames.append((kind, bytes(self.inbox[FRAME.size : FRAME.size + size])))
            del self.inbox[: FRAME.size + size]
        return frames

    def close(self) -> None:
        try:
            self.conn.close()
        except OSError:
            pass


class Scrollback:
    """The newest output, up to MAX_BUFFER bytes: what an attach gets first."""

    def __init__(self) -> None:
        self.chunks: Deque[bytes] = deque()
        self.size = 0

    def add(self, data: bytes) -> None:
        self.chunks.append(data)
        self.size += len(data)
        while self.size > MAX_BUFFER and self.chunks:
            self.size -= len(self.chunks.popleft())

    def value(self) -> bytes:
        return b"".join(self.chunks)


def _set_size(fd: int, rows: int, cols: int) -> None:
    import fcntl
    import termios

    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def _console_command() -> Sequence[str]:
    return [
        sys.executable,
        "-c",
        "import sys; sys.argv=['anka']; from anka.cli.main import main; main()",
    ]


# Run first in the console's process: its terminal becomes its own, then it becomes the console.
# No Python code runs between fork and exec in the owner, which is unsafe once it has threads.
WRAP = (
    "import fcntl, os, sys, termios\n"
    "try:\n"
    "    fcntl.ioctl(0, termios.TIOCSCTTY, 0)\n"
    "except OSError:\n"
    "    pass\n"
    "os.execv(sys.argv[1], sys.argv[1:])\n"
)


def _send_safe(link: Link, kind: bytes, payload: bytes = b"") -> bool:
    try:
        link.send(kind, payload)
        return True
    except OSError:
        return False


def _drain(master: int, scrollback: Scrollback, client: Optional[Link]) -> None:
    """Read what the console wrote before it ended, for a short time only."""
    for _ in range(64):
        ready, _, _ = select.select([master], [], [], 0.05)
        if not ready:
            return
        try:
            data = os.read(master, 4096)
        except OSError:
            return
        if not data:
            return
        scrollback.add(data)
        if client:
            _send_safe(client, OUT, data)


def serve(name: str, project: Path, command: Optional[Sequence[str]] = None) -> int:
    """Own the console in a pseudo terminal until it ends. Run by `anka keep`, detached."""
    import pty

    path = socket_path(name)
    if _alive(path):
        raise KeepError(t("A console named {name} is already kept.", name=name))
    # Bind and listen under another name, then rename: nobody sees the socket before it answers.
    starting = path.with_name(path.name + ".starting")
    starting.unlink(missing_ok=True)
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(starting))
    os.chmod(starting, 0o600)
    listener.listen(4)
    os.replace(starting, path)
    master, slave = pty.openpty()
    _set_size(master, 40, 120)
    argv = list(command) if command else list(_console_command())
    child = subprocess.Popen(
        [sys.executable, "-c", WRAP, *argv],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        cwd=str(project),
        start_new_session=True,  # Its own session, and the pseudo terminal becomes its terminal.
        close_fds=True,
    )
    os.close(slave)
    scrollback = Scrollback()
    fresh: List[Link] = []  # Connected, not yet said what they are: a ping never takes the place.
    client: Optional[Link] = None
    pending: Optional[Link] = None
    busy_text = t("Another terminal is attached. Take over? y or n").encode("utf-8")
    try:
        while True:
            if child.poll() is not None:
                break
            held = [link for link in (client, pending) if link is not None]
            watch = [listener, master] + [link.conn for link in fresh + held]
            ready, _, _ = select.select(watch, [], [], 0.5)
            if listener in ready:
                conn, _ = listener.accept()
                if peer_uid(conn) in (os.getuid(), None):
                    fresh.append(Link(conn))
                else:
                    conn.close()  # Someone else's user id: nothing is said.
            if master in ready:
                try:
                    data = os.read(master, 4096)
                except OSError:
                    break  # The console has ended: the pseudo terminal is closed.
                scrollback.add(data)
                if client and not _send_safe(client, OUT, data):
                    client.close()
                    client = None
            for link in list(fresh) + held:
                if link.conn not in ready:
                    continue
                try:
                    frames = link.read()
                except (OSError, KeepError):
                    frames = None
                if frames is None:  # Gone: the console goes on without this terminal.
                    link.close()
                    fresh = [item for item in fresh if item is not link]
                    client = None if link is client else client
                    pending = None if link is pending else pending
                    continue
                for kind, payload in frames:
                    if link in fresh:
                        if kind != HELLO:
                            continue
                        fresh = [item for item in fresh if item is not link]
                        if payload == PING:
                            link.close()
                            break
                        if client is None:
                            client = link
                            _send_safe(client, OUT, scrollback.value())
                        elif pending is None:
                            pending = link
                            _send_safe(pending, BUSY, busy_text)
                        else:
                            link.close()
                            break
                    elif link is client:
                        if kind == IN:
                            os.write(master, payload)
                        elif kind == WIN and len(payload) == 4:
                            _set_size(master, *struct.unpack("HH", payload))
                    elif link is pending:
                        if kind == YES:  # The old terminal is told and then dropped.
                            if client:
                                _send_safe(client, KICK)
                                client.close()
                            client, pending = link, None
                            _send_safe(client, OUT, scrollback.value())
                            break
                        if kind == NO:  # The new terminal said no: it goes away.
                            pending = None
                            link.close()
                            break
                        # Anything else, such as its window size, waits for the answer.
    finally:
        _drain(master, scrollback, client)  # What the console printed last is not lost.
        if client:
            _send_safe(client, END)
            client.close()
        if pending:
            pending.close()
        for link in fresh:
            link.close()
        listener.close()
        path.unlink(missing_ok=True)
        try:
            os.close(master)
        except OSError:
            pass
        if child.poll() is None:
            child.kill()
        child.wait()
    return child.returncode or 0


def start(name: str, project: Path) -> None:
    """Start the detached owner of the console, and wait until its socket answers."""
    if not supported():
        raise KeepError(_not_here())
    if name in names():
        raise KeepError(t("A console named {name} is already kept.", name=name))
    subprocess.Popen(
        [sys.executable, "-m", "anka.cli.keep", "--serve", name, str(project)],
        cwd=str(project),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,  # Its own session: closing this terminal does not reach it.
        close_fds=True,
    )
    deadline = time.monotonic() + START_SECONDS
    while time.monotonic() < deadline:
        if name in names():
            return
        select.select([], [], [], 0.1)  # A short wait for the owner, not a fixed sleep.
    raise KeepError(t("The kept console did not start."))


def _not_here() -> str:
    return t("Keeping a console is not on Windows yet. Use WSL, or keep the terminal open.")


def _read_line(fd: int) -> bytes:
    """One typed line, read byte by byte so that nothing after it is taken."""
    line = b""
    while True:
        char = os.read(fd, 1)
        if not char or char in b"\r\n":
            return line
        line += char


def _send_size(link: Link, fd: int) -> None:
    import fcntl
    import termios

    try:
        rows, cols = struct.unpack("HHHH", fcntl.ioctl(fd, termios.TIOCGWINSZ, b"\0" * 8))[:2]
    except OSError:
        rows, cols = 40, 120
    link.send(WIN, struct.pack("HH", rows, cols))


def attach(name: str, stdin_fd: int = 0, stdout_fd: int = 1) -> str:
    """Connect to a kept console and show it. Returns why the attach ended."""
    import signal
    import termios
    import tty

    if not supported():
        raise KeepError(_not_here())
    path = socket_path(name)
    if not _alive(path):
        raise KeepError(t("No kept console named {name}. See them with: anka attach", name=name))
    conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    conn.connect(str(path))
    link = Link(conn)
    interactive = os.isatty(stdin_fd)
    saved = termios.tcgetattr(stdin_fd) if interactive else None
    resized = [True]

    def _winch(*_: object) -> None:
        resized[0] = True

    previous = signal.signal(signal.SIGWINCH, _winch) if interactive else None
    reason = t("Detached.")
    try:
        if interactive:
            tty.setraw(stdin_fd)  # Raw before the screen arrives: a key is not held back.
        link.send(HELLO, b"A")  # Attach: this terminal asks for the console.
        _send_size(link, stdin_fd)
        while True:
            if resized[0]:
                resized[0] = False
                _send_size(link, stdin_fd)
            ready, _, _ = select.select([stdin_fd, conn], [], [], 0.5)
            if stdin_fd in ready:
                data = os.read(stdin_fd, 1024)
                if not data or DETACH in data:
                    break
                link.send(IN, data)
            if conn in ready:
                frames = link.read()
                if frames is None:
                    reason = t(
                        "The console is kept running. Attach again with: anka attach {name}",
                        name=name,
                    )
                    break
                done = False
                for kind, payload in frames:
                    if kind == OUT:
                        os.write(stdout_fd, payload)
                    elif kind == BUSY:
                        os.write(stdout_fd, payload + b"\r\n")
                        yes = _read_line(stdin_fd).strip().lower() in YES_ANSWERS
                        link.send(YES if yes else NO)
                        if not yes:
                            reason = t("Another terminal keeps the console.")
                            done = True
                    elif kind == KICK:
                        reason = t("Another terminal took the console over.")
                        done = True
                    elif kind == END:
                        reason = t("The console has ended.")
                        done = True
                if done:
                    break
    finally:
        if interactive and saved is not None:
            termios.tcsetattr(
                stdin_fd, termios.TCSANOW, saved
            )  # A stuck terminal must not hold the exit.
            signal.signal(signal.SIGWINCH, previous)
        link.close()
    return reason


def keep_now(name: str, project: Path) -> str:
    """`anka keep NAME`: start the console if it is not kept yet, then show it here."""
    if name not in names():
        start(name, project)
    return attach(name)


def listing() -> str:
    """`anka attach` without a name: the kept consoles, or a plain sentence that there are none."""
    if not supported():
        raise KeepError(_not_here())
    found = names()
    if not found:
        return t("No console is kept. Start one with: anka keep")
    return "\n".join(found)


def main(argv: Sequence[str]) -> int:
    """`python -m anka.cli.keep --serve NAME FOLDER`: the detached owner of a kept console."""
    if len(argv) == 3 and argv[0] == "--serve":
        return serve(argv[1], Path(argv[2]))
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
