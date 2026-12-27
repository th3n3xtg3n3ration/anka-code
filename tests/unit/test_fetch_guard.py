# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""fetch_url: a name is checked to be public, and the connection goes to the address checked."""

import http.server
import socket
import threading
import urllib.request

import pytest

from anka.agent import tools


def _answers(address):
    return lambda host, port, **_k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]


def _dialed(monkeypatch, addresses, dead=""):
    """Every address a connection is tried at; nothing really leaves this computer."""
    seen = []

    class Sock:
        def __init__(self, *_a):
            pass

        def settimeout(self, _seconds):
            pass

        def close(self):
            pass

        def connect(self, address):
            seen.append(address)
            if address[0] == dead:
                raise OSError("no route")

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, **_k: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (item, port)) for item in addresses
        ],
    )
    monkeypatch.setattr(socket, "socket", Sock)
    return seen


def test_a_name_that_resolves_to_a_private_address_is_refused(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _answers("10.0.0.9"))
    with pytest.raises(tools.ToolError, match="not an address on the internet"):
        tools._fetch("http://docs.example.test/", "docs.example.test")


def test_a_public_name_is_dialed_at_the_address_that_was_checked(monkeypatch):
    dialed = _dialed(monkeypatch, ["93.184.216.34"])
    tools._dial("docs.example.test", 80, 5)
    assert dialed == [("93.184.216.34", 80)]


def test_the_next_address_is_tried_when_the_first_leads_nowhere(monkeypatch):
    dialed = _dialed(monkeypatch, ["93.184.216.34", "93.184.216.35"], dead="93.184.216.34")
    tools._dial("docs.example.test", 80, 5)
    assert dialed == [("93.184.216.34", 80), ("93.184.216.35", 80)]


def test_one_private_address_among_public_ones_is_enough_to_refuse(monkeypatch):
    dialed = _dialed(monkeypatch, ["93.184.216.34", "10.0.0.9"])
    with pytest.raises(OSError, match="not an address on the internet"):
        tools._dial("docs.example.test", 80, 5)
    assert dialed == []


def test_behind_a_proxy_of_the_system_the_usual_way_is_taken(monkeypatch):
    taken = []
    for name in ("http", "https"):
        plain = getattr(urllib.request, f"{name.upper()}Handler")
        monkeypatch.setattr(plain, f"{name}_open", lambda _self, _req, n=name: taken.append(n))
        request = urllib.request.Request(f"{name}://docs.example.test/")
        request.set_proxy("proxy.example.test:8080", "http")
        pinned = getattr(tools, f"_Pinned{name.upper()}Handler")()
        getattr(pinned, f"{name}_open")(request)
    assert taken == ["http", "https"]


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
