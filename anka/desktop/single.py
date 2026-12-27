# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""One Anka Desktop window at a time: a second `anka desktop` brings the open one back.

The open window writes a lock file in the settings folder, readable by its owner only, with a
loopback port and a secret token. A later start connects to that port, gives the token, and asks
the window to show itself (and to open a folder). Nothing listens but on 127.0.0.1, and nothing
is answered without the token.
"""

from __future__ import annotations

import hmac
import json
import os
import secrets
import socket
import threading
from pathlib import Path
from typing import Callable, Optional

from anka.workspace import config_root

LOCK_NAME = "desktop.lock"
TIMEOUT_SECONDS = 3.0
MAX_LINE = 8192


def lock_path() -> Path:
    return config_root() / LOCK_NAME


def _write_private(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as target:
        target.write(data)
    os.replace(temporary, path)


def _read_lock() -> Optional[dict]:
    try:
        with open(lock_path(), "rb") as source:
            info = json.loads(source.read(MAX_LINE).decode("utf-8"))
    except (OSError, ValueError):
        return None
    return info if isinstance(info, dict) else None


class Keeper:
    """The window that is open: it answers the asks of later starts with `on_show(folder)`."""

    def __init__(self, on_show: Callable[[str], None]) -> None:
        self._on_show = on_show
        self._token = secrets.token_urlsafe(24)
        self._server: Optional[socket.socket] = None

    def start(self) -> None:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            server.bind(("127.0.0.1", 0))
            server.listen(4)
            _write_private(
                lock_path(),
                json.dumps({"port": server.getsockname()[1], "token": self._token}).encode(),
            )
        except OSError:
            server.close()
            raise
        self._server = server
        threading.Thread(target=self._serve, name="anka-desktop-asks", daemon=True).start()

    def stop(self) -> None:
        """Stop answering and remove the lock, if it is still this window's."""
        server, self._server = self._server, None
        if server is not None:
            server.close()
        info = _read_lock()
        if info is not None and hmac.compare_digest(str(info.get("token", "")), self._token):
            try:
                os.remove(lock_path())
            except OSError:
                pass

    def _serve(self) -> None:
        server = self._server
        while server is not None:
            try:
                conn, _address = server.accept()
            except OSError:  # Closed by stop().
                return
            threading.Thread(target=self._answer, args=(conn,), daemon=True).start()

    def _answer(self, conn: socket.socket) -> None:
        with conn:
            conn.settimeout(TIMEOUT_SECONDS)
            try:
                asked = json.loads(conn.makefile("rb").readline(MAX_LINE).decode("utf-8"))
            except (OSError, ValueError):
                return
            token = asked.get("token") if isinstance(asked, dict) else None
            if not isinstance(token, str) or not hmac.compare_digest(token, self._token):
                return
            folder = asked.get("folder")
            try:  # Answered first: opening a folder may take longer than the other start waits.
                conn.sendall(b'{"ok": true}\n')
            except OSError:
                return
        self._on_show(folder if isinstance(folder, str) else "")


def ask_shown(folder: str = "") -> bool:
    """Show the window that is already open; False when no open window answers."""
    info = _read_lock()
    if (
        info is None
        or not isinstance(info.get("port"), int)
        or not isinstance(info.get("token"), str)
    ):
        return False
    try:
        with socket.create_connection(("127.0.0.1", info["port"]), TIMEOUT_SECONDS) as conn:
            conn.settimeout(TIMEOUT_SECONDS)
            conn.sendall(json.dumps({"token": info["token"], "folder": folder}).encode() + b"\n")
            answer = json.loads(conn.makefile("rb").readline(MAX_LINE).decode("utf-8"))
    except (OSError, ValueError):
        return False  # Nothing answers: the lock is left over from a window that ended.
    return isinstance(answer, dict) and answer.get("ok") is True
