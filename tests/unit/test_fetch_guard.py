# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""fetch_url: a name is checked to be public, and the connection goes to the address checked."""

import http.server
import socket
import threading

import pytest

from anka.agent import tools


def _answers(address):
    return lambda host, port, **_k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]


def test_a_name_that_resolves_to_a_private_address_is_refused(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _answers("10.0.0.9"))
    with pytest.raises(tools.ToolError, match="not an address on the internet"):
        tools._fetch("http://docs.example.test/", "docs.example.test")


def test_a_public_name_is_dialed_at_the_address_that_was_checked(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _answers("93.184.216.34"))
    family, sockaddr = tools._dial_address("docs.example.test", 80)
    assert family == socket.AF_INET and sockaddr == ("93.184.216.34", 80)


class _Text(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = b"hello from this computer"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


def test_an_address_the_user_named_on_this_computer_still_works():
    server = http.server.HTTPServer(("127.0.0.1", 0), _Text)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        text = tools._fetch(f"http://127.0.0.1:{server.server_port}/", "127.0.0.1")
    finally:
        server.shutdown()
    assert text == "hello from this computer"
