# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Stand-ins on loopback for Slack and Discord: a JSON web server and a WebSocket server.

They speak the wire format only: the WebSocket server writes unmasked frames like a real server,
and it reads masked frames like a real client sends. Nothing here reaches a real service.
"""

from __future__ import annotations

import base64
import hashlib
import json
import socket
import struct
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Tuple

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class JsonFake(ThreadingHTTPServer):
    """Answers each request with routes(method, path, headers, body) -> (status, JSON)."""

    def __init__(self, routes: Callable[[str, str, Dict[str, str], Any], Tuple[int, Any]]) -> None:
        self.routes = routes
        self.calls: List[Tuple[str, str, Dict[str, str], Any]] = []
        super().__init__(("127.0.0.1", 0), _JsonHandler)
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    def stop(self) -> None:
        self.shutdown()
        self.server_close()


class _JsonHandler(BaseHTTPRequestHandler):
    def _serve(self) -> None:
        size = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(size) if size else b""
        kind = self.headers.get("Content-Type") or ""
        body: Any = raw  # Files and forms arrive as bytes; JSON is read as JSON.
        if raw and kind.startswith("application/json"):
            body = json.loads(raw)
        headers = {key.lower(): value for key, value in self.headers.items()}
        server: JsonFake = self.server  # type: ignore[assignment]
        server.calls.append((self.command, self.path, headers, body))
        status, answer = server.routes(self.command, self.path, headers, body)
        data = json.dumps(answer).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = _serve  # noqa: N815 - stdlib naming
    do_POST = _serve  # noqa: N815 - stdlib naming

    def log_message(self, *args: Any) -> None:  # Quiet tests.
        return


class Conn:
    """One accepted WebSocket: frames in and out, like a real server."""

    def __init__(self, sock: socket.socket) -> None:
        self.sock = sock
        self.buf = b""
        self.masked_seen = 0

    def _read(self, count: int) -> bytes:
        while len(self.buf) < count:
            piece = self.sock.recv(65536)
            if not piece:
                raise ConnectionError("client closed")
            self.buf += piece
        out, self.buf = self.buf[:count], self.buf[count:]
        return out

    def send_frame(self, opcode: int, payload: bytes, fin: bool = True) -> None:
        head = bytes([(0x80 if fin else 0) | opcode])
        size = len(payload)
        if size < 126:
            head += bytes([size])
        elif size < 65536:
            head += bytes([126]) + struct.pack("!H", size)
        else:
            head += bytes([127]) + struct.pack("!Q", size)
        self.sock.sendall(head + payload)

    def send_json(self, data: Any) -> None:
        self.send_frame(1, json.dumps(data).encode("utf-8"))

    def read_frame(self) -> Tuple[bool, int, bytes]:
        first, second = self._read(2)
        size = second & 0x7F
        if size == 126:
            (size,) = struct.unpack("!H", self._read(2))
        elif size == 127:
            (size,) = struct.unpack("!Q", self._read(8))
        mask = self._read(4) if second & 0x80 else b""
        payload = self._read(size)
        if mask:
            self.masked_seen += 1
            payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        return bool(first & 0x80), first & 0x0F, payload

    def read_json(self) -> Any:
        """The next text message from the client, as JSON; control frames are skipped."""
        while True:
            fin, opcode, payload = self.read_frame()
            if opcode == 1:
                return json.loads(payload.decode("utf-8"))


class WsFake:
    """Accepts WebSocket connections on loopback; script(conn, number) runs for each one."""

    def __init__(self, script: Callable[[Conn, int], None]) -> None:
        self.script = script
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(8)
        self.number = 0
        self.errors: List[BaseException] = []
        self.thread = threading.Thread(target=self._accept, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"ws://127.0.0.1:{self.listener.getsockname()[1]}/"

    def _accept(self) -> None:
        while True:
            try:
                sock, _ = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(sock,), daemon=True).start()

    def _serve(self, sock: socket.socket) -> None:
        sock.settimeout(
            5.0
        )  # A client that never answers ends the script, it does not hang the test.
        try:
            head = b""
            while b"\r\n\r\n" not in head:
                piece = sock.recv(4096)
                if not piece:
                    return
                head += piece
            key = ""
            for line in head.split(b"\r\n\r\n", 1)[0].decode("latin-1").split("\r\n")[1:]:
                name, _, value = line.partition(":")
                if name.strip().lower() == "sec-websocket-key":
                    key = value.strip()
            accept = base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest()).decode(
                "ascii"
            )
            sock.sendall(
                (
                    "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                    f"Connection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n"
                ).encode("ascii")
            )
            self.number += 1
            self.script(Conn(sock), self.number)
        except BaseException as exc:  # Kept for the test to see; a closed socket ends a script.
            self.errors.append(exc)
        finally:
            try:
                sock.close()
            except OSError:
                pass

    def stop(self) -> None:
        self.listener.close()
