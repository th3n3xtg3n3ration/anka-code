# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A small client for the DevTools protocol of one browser page, over a plain socket.

Only what looking at a page needs: a websocket of one connection, text messages, and commands
with their answers. Nothing else of the protocol is spoken, and nothing is kept between pages.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import struct
import threading
import time
import urllib.request
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlsplit

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class Closed(RuntimeError):
    """The connection ended, or the time or the stop was reached."""


class Idle(Exception):
    """Nothing came before the time asked for."""


class DevToolsError(RuntimeError):
    """The browser answered a command with an error."""


class DevTools:
    def __init__(
        self,
        url: str,
        deadline: float,
        stop: threading.Event,
        on_event: Callable[[str, Dict[str, Any]], None],
    ) -> None:
        parts = urlsplit(url)
        if parts.scheme != "ws" or parts.hostname != "127.0.0.1":
            raise Closed("the browser's address is not on this computer")
        self.deadline = deadline
        self.stop = stop
        self.on_event = on_event
        # Set by the page: true while a question of the page is open. Then a command that waits
        # for the page (a click that the question blocks) gives up at once; the answer is sent.
        self.asking: Optional[Callable[[], bool]] = None
        self.buffer = bytearray()
        self.next_id = 0
        self.sock = socket.create_connection((parts.hostname, parts.port), timeout=0.2)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        self.sock.sendall(
            (
                f"GET {parts.path} HTTP/1.1\r\nHost: {parts.netloc}\r\nUpgrade: websocket\r\n"
                f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            ).encode("ascii")
        )
        head = self._until(b"\r\n\r\n")
        accept = base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest())
        if b" 101 " not in head.split(b"\r\n", 1)[0] or accept not in head:
            raise Closed("the browser did not accept the connection")

    def close(self) -> None:
        try:
            self._send(0x8, b"")
        except OSError:
            pass
        self.sock.close()

    def call(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Send a command and wait for its answer; events that come meanwhile are passed on."""
        if method != "Page.handleJavaScriptDialog" and self._asking():
            return {}  # The page holds a question: nothing answers until it is answered.
        self.next_id += 1
        wanted = self.next_id
        self._send_text({"id": wanted, "method": method, "params": params or {}})
        while True:
            try:
                message = self._message(self.deadline)
            except Idle as exc:
                raise Closed(f"the browser did not answer {method} in time") from exc
            if message.get("id") == wanted:
                if "error" in message:
                    raise DevToolsError(str(message["error"].get("message", "error")))
                return message.get("result", {})
            self._event(message)
            if method != "Page.handleJavaScriptDialog" and self._asking():
                return {}

    def _asking(self) -> bool:
        return bool(self.asking and self.asking())

    def send(self, method: str, params: Optional[Dict[str, Any]] = None) -> None:
        """Send a command whose answer is not waited for, such as one that lets a request on."""
        self.next_id += 1
        self._send_text({"id": self.next_id, "method": method, "params": params or {}})

    def pump(self, seconds: float) -> None:
        """Pass on the events that come within these seconds."""
        until = min(self.deadline, time.monotonic() + seconds)
        while True:
            try:
                self._event(self._message(until))
            except Idle:
                return

    def _event(self, message: Dict[str, Any]) -> None:
        if "method" in message:
            self.on_event(message["method"], message.get("params", {}))

    def _message(self, until: float) -> Dict[str, Any]:
        parts = bytearray()
        while True:
            opcode, payload, last = self._frame(until)
            if opcode == 0x8:
                raise Closed("the browser closed the connection")
            if opcode == 0x9:
                self._send(0xA, payload)
                continue
            if opcode == 0xA:
                continue
            parts += payload
            if last:
                return json.loads(bytes(parts).decode("utf-8"))

    def _until(self, marker: bytes) -> bytes:
        while marker not in self.buffer:
            self._fill(len(self.buffer) + 1, self.deadline)
        end = self.buffer.index(marker) + len(marker)
        head = bytes(self.buffer[:end])
        del self.buffer[:end]
        return head

    def _frame(self, until: float):
        self._fill(2, until)
        first, second = self.buffer[0], self.buffer[1] & 0x7F
        offset = 2
        if second == 126:
            self._fill(4, until)
            second = struct.unpack(">H", bytes(self.buffer[2:4]))[0]
            offset = 4
        elif second == 127:
            self._fill(10, until)
            second = struct.unpack(">Q", bytes(self.buffer[2:10]))[0]
            offset = 10
        self._fill(offset + second, until)
        payload = bytes(self.buffer[offset : offset + second])
        del self.buffer[: offset + second]
        return first & 0x0F, payload, bool(first & 0x80)

    def _fill(self, size: int, until: float) -> None:
        while len(self.buffer) < size:
            if self.stop.is_set():
                raise Closed("stopped")
            if time.monotonic() >= until:
                if until >= self.deadline:
                    raise Closed("the time limit was reached")
                raise Idle()
            try:
                data = self.sock.recv(65536)
            except socket.timeout:
                continue
            except OSError as exc:
                raise Closed("the browser connection failed") from exc
            if not data:
                raise Closed("the browser closed the connection")
            self.buffer += data

    def _send_text(self, value: Dict[str, Any]) -> None:
        self._send(0x1, json.dumps(value).encode("utf-8"))

    def _send(self, opcode: int, payload: bytes) -> None:
        # A client must mask what it sends.
        mask = os.urandom(4)
        size = len(payload)
        if size < 126:
            header = struct.pack(">BB", 0x80 | opcode, 0x80 | size)
        elif size < 65536:
            header = struct.pack(">BBH", 0x80 | opcode, 0x80 | 126, size)
        else:
            header = struct.pack(">BBQ", 0x80 | opcode, 0x80 | 127, size)
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        self.sock.sendall(header + mask + masked)


def page_socket(port: int, deadline: float) -> Optional[str]:
    """The address of the first page the browser has open, from its own list."""
    request = urllib.request.Request(f"http://127.0.0.1:{port}/json/list")
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(request, timeout=2) as response:
                pages: Any = json.loads(response.read().decode("utf-8"))
        except (OSError, ValueError):
            time.sleep(0.05)  # The browser is still starting.
            continue
        for item in pages:
            if item.get("type") == "page" and item.get("webSocketDebuggerUrl"):
                return str(item["webSocketDebuggerUrl"])
    return None
