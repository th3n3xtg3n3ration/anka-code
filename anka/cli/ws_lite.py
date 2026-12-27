# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A small WebSocket client on the standard library, for Slack's and Discord's live connections.

It reads text messages and answers pings; it sends text. Nothing else is needed, so no package is
added. Limits: a frame or a message over MAX_MESSAGE bytes ends the connection; the handshake must
carry the right accept key; certificates are checked for wss://.
"""

from __future__ import annotations

import base64
import hashlib
import os
import socket
import ssl
import struct
from typing import Optional, Tuple
from urllib.parse import urlsplit

from anka.cli.language import t

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_MESSAGE = 1024 * 1024
MAX_HANDSHAKE = 16 * 1024


class SocketClosed(ConnectionError):
    """The other end closed the connection, or sent something this client does not accept."""


def _accept_key(key: str) -> str:
    return base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest()).decode("ascii")


class WebSocket:
    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock
        self._buffer = b""
        self._parts: list = []  # Fragments of a message that is not complete yet.
        self._size = 0
        self.closed = False

    @classmethod
    def connect(cls, url: str, timeout: float = 20.0, local_test: bool = False) -> "WebSocket":
        parts = urlsplit(url)
        secure = parts.scheme == "wss"
        if parts.scheme not in ("wss", "ws") or not parts.hostname:
            raise SocketClosed(t("the address is not a websocket address"))
        if not secure and not (local_test and parts.hostname in ("127.0.0.1", "localhost")):
            raise SocketClosed(t("only wss:// addresses are used"))
        port = parts.port or (443 if secure else 80)
        raw = socket.create_connection((parts.hostname, port), timeout=timeout)
        if secure:
            raw = ssl.create_default_context().wrap_socket(raw, server_hostname=parts.hostname)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        host = parts.hostname if parts.port is None else f"{parts.hostname}:{parts.port}"
        raw.sendall(
            (
                f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\n"
                f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n"
            ).encode("ascii")
        )
        head = b""
        while b"\r\n\r\n" not in head:
            piece = raw.recv(4096)
            if not piece or len(head) > MAX_HANDSHAKE:
                raw.close()
                raise SocketClosed(t("the connection did not complete the handshake"))
            head += piece
        headers, rest = head.split(b"\r\n\r\n", 1)
        lines = headers.decode("latin-1").split("\r\n")
        found = {}
        for line in lines[1:]:
            name, _, value = line.partition(":")
            found[name.strip().lower()] = value.strip()
        if not lines[0].startswith("HTTP/1.1 101") or found.get(
            "sec-websocket-accept"
        ) != _accept_key(key):
            raw.close()
            raise SocketClosed(t("the server did not accept the websocket"))
        client = cls(raw)
        client._buffer = rest
        return client

    def send_text(self, text: str) -> None:
        data = text.encode("utf-8")
        mask = os.urandom(4)
        header = bytes([0x81])
        if len(data) < 126:
            header += bytes([0x80 | len(data)])
        elif len(data) < 65536:
            header += bytes([0x80 | 126]) + struct.pack("!H", len(data))
        else:
            header += bytes([0x80 | 127]) + struct.pack("!Q", len(data))
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(data))
        self._sock.sendall(header + mask + masked)

    def _frame(self) -> Optional[Tuple[bool, int, bytes]]:
        """One complete frame from the buffer, or None; the buffer keeps a partial one."""
        buf = self._buffer
        if len(buf) < 2:
            return None
        fin, opcode, length = bool(buf[0] & 0x80), buf[0] & 0x0F, buf[1] & 0x7F
        position = 2
        if length == 126:
            if len(buf) < 4:
                return None
            (length,) = struct.unpack("!H", buf[2:4])
            position = 4
        elif length == 127:
            if len(buf) < 10:
                return None
            (length,) = struct.unpack("!Q", buf[2:10])
            position = 10
        if buf[1] & 0x80:  # Servers never mask; a masked frame is not from a server.
            raise SocketClosed(t("the server sent a masked frame"))
        if length > MAX_MESSAGE:
            raise SocketClosed(t("the message is too big"))
        if len(buf) < position + length:
            return None
        payload = buf[position : position + length]
        self._buffer = buf[position + length :]
        return fin, opcode, payload

    def recv(self, timeout: Optional[float] = None) -> Optional[str]:
        """The next text message; None when the time is up first. Raises SocketClosed at the end."""
        self._sock.settimeout(timeout)
        while True:
            frame = self._frame()
            if frame is None:
                try:
                    piece = self._sock.recv(65536)
                except socket.timeout:
                    return None
                if not piece:
                    self.closed = True
                    raise SocketClosed("the connection ended")
                self._buffer += piece
                continue
            fin, opcode, payload = frame
            if opcode == 0x8:  # Close: answer once and end.
                self.closed = True
                raise SocketClosed(t("the server closed the connection"))
            if opcode == 0x9:  # Ping: the same data back as a masked pong (clients always mask).
                if len(payload) < 126:
                    mask = os.urandom(4)
                    masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
                    self._sock.sendall(bytes([0x8A, 0x80 | len(payload)]) + mask + masked)
                continue
            if opcode == 0xA or opcode == 0x2:  # Pong and binary messages are not used.
                continue
            if opcode in (0x1, 0x0):
                self._size += len(payload)
                if self._size > MAX_MESSAGE:
                    raise SocketClosed(t("the message is too big"))
                self._parts.append(payload)
                if fin:
                    data = b"".join(self._parts)
                    self._parts, self._size = [], 0
                    try:
                        return data.decode("utf-8")
                    except UnicodeDecodeError:
                        raise SocketClosed(t("a message is not UTF-8")) from None
                continue
            raise SocketClosed("an unknown frame")

    def close(self) -> None:
        if not self.closed:
            try:
                self._sock.sendall(bytes([0x88, 0x80]) + os.urandom(4))  # Empty close, masked.
            except OSError:
                pass
        self.closed = True
        try:
            self._sock.close()
        except OSError:
            pass
