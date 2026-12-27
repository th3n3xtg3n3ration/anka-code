# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tests for the stdlib WebSocket client used by Slack and Discord: a stand-in server on loopback."""

from __future__ import annotations

import socket
import threading

import pytest

from anka.cli import ws_lite
from anka.cli.ws_lite import SocketClosed, WebSocket
from tests.chat_fakes import WsFake


def test_text_comes_back_and_client_frames_are_masked(tmp_path):
    seen = {}

    def script(conn, number):
        conn.send_json({"type": "hello"})
        seen["said"] = conn.read_json()
        seen["masked"] = conn.masked_seen
        conn.send_json({"type": "bye"})

    fake = WsFake(script)
    try:
        ws = WebSocket.connect(fake.url, local_test=True)
        assert ws.recv(timeout=5) == '{"type": "hello"}'
        ws.send_text('{"envelope_id": "e1"}')
        assert ws.recv(timeout=5) == '{"type": "bye"}'
        assert seen["said"] == {"envelope_id": "e1"}
        assert seen["masked"] >= 1  # A client must mask every frame it sends.
        assert fake.errors == []
        ws.close()
    finally:
        fake.stop()


def test_a_message_in_pieces_is_joined(tmp_path):
    def script(conn, number):
        conn.send_frame(1, b"hel", fin=False)
        conn.send_frame(0, b"lo ", fin=False)
        conn.send_frame(0, "wörld".encode("utf-8"), fin=True)

    fake = WsFake(script)
    try:
        ws = WebSocket.connect(fake.url, local_test=True)
        assert ws.recv(timeout=5) == "hello wörld"
        ws.close()
    finally:
        fake.stop()


def test_a_ping_is_answered_with_a_masked_pong():
    got = {}

    def script(conn, number):
        conn.send_frame(9, b"keep")
        fin, opcode, payload = conn.read_frame()
        got["pong"] = (opcode, payload)
        conn.send_json({"after": True})

    fake = WsFake(script)
    try:
        ws = WebSocket.connect(fake.url, local_test=True)
        assert ws.recv(timeout=5) == '{"after": true}'
        assert got["pong"] == (0xA, b"keep")
        ws.close()
    finally:
        fake.stop()


def test_a_partial_frame_waits_for_the_rest_and_nothing_is_lost():
    first_part_sent = threading.Event()
    rest_may_go = threading.Event()

    def script(conn, number):
        payload = b'{"op": 11}'
        conn.sock.sendall(bytes([0x81, len(payload)]) + payload[:4])
        first_part_sent.set()
        rest_may_go.wait(5)
        conn.sock.sendall(payload[4:])

    fake = WsFake(script)
    try:
        ws = WebSocket.connect(fake.url, local_test=True)
        assert ws.recv(timeout=0.05) is None  # The time is up with half a frame in the buffer.
        assert first_part_sent.wait(5)
        rest_may_go.set()
        assert ws.recv(timeout=5) == '{"op": 11}'
        ws.close()
    finally:
        fake.stop()


def test_a_close_from_the_server_ends_the_connection():
    fake = WsFake(lambda conn, number: conn.send_frame(8, b""))
    try:
        ws = WebSocket.connect(fake.url, local_test=True)
        with pytest.raises(SocketClosed):
            ws.recv(timeout=5)
        assert ws.closed
    finally:
        fake.stop()


def test_a_message_that_is_too_big_ends_the_connection(monkeypatch):
    monkeypatch.setattr(ws_lite, "MAX_MESSAGE", 100)
    fake = WsFake(lambda conn, number: conn.send_frame(1, b"x" * 101))
    try:
        ws = WebSocket.connect(fake.url, local_test=True)
        with pytest.raises(SocketClosed):
            ws.recv(timeout=5)
    finally:
        fake.stop()


def test_text_that_is_not_utf8_ends_the_connection():
    fake = WsFake(lambda conn, number: conn.send_frame(1, b"\xff\xfe"))
    try:
        ws = WebSocket.connect(fake.url, local_test=True)
        with pytest.raises(SocketClosed):
            ws.recv(timeout=5)
    finally:
        fake.stop()


def test_a_masked_frame_from_the_server_is_refused():
    def script(conn, number):
        conn.sock.sendall(bytes([0x81, 0x80 | 2]) + b"\x00\x00\x00\x00" + b"hi")

    fake = WsFake(script)
    try:
        ws = WebSocket.connect(fake.url, local_test=True)
        with pytest.raises(SocketClosed):
            ws.recv(timeout=5)
    finally:
        fake.stop()


def test_a_wrong_accept_key_is_refused():
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)

    def serve():
        sock, _ = listener.accept()
        sock.recv(4096)
        sock.sendall(b"HTTP/1.1 101 Switching Protocols\r\nSec-WebSocket-Accept: wrong\r\n\r\n")
        sock.close()

    threading.Thread(target=serve, daemon=True).start()
    try:
        with pytest.raises(SocketClosed):
            WebSocket.connect(f"ws://127.0.0.1:{listener.getsockname()[1]}/", local_test=True)
    finally:
        listener.close()


def test_a_plain_address_away_from_loopback_is_never_used():
    with pytest.raises(SocketClosed):
        WebSocket.connect("ws://chat.example.com/")
    with pytest.raises(SocketClosed):
        WebSocket.connect("http://127.0.0.1:9/")
