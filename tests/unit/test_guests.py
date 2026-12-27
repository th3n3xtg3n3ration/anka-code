# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Guests join the phone page from a link: their own code, looking only, suggestions as data."""

from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path

import pytest

from anka.screen import guests as guests_module
from anka.screen.phone import COOKIE, MAX_WRONG_CODES, PhoneServer, PhoneTerminal


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def server(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ANKA_LANG", "en")  # The texts are checked in English here.
    folder = tmp_path / "project"
    folder.mkdir()
    clock = Clock()
    srv = PhoneServer(folder, "127.0.0.1", 0, test_loopback=True, clock=clock)
    srv.clock = clock
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield srv
    finally:
        srv.shutdown()
        srv.server_close()


def request(srv, method, path, *, cookie=None, body=None, token=True):
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
    headers = {"Host": srv.allowed_host}
    if method == "POST":
        headers["Origin"] = srv.allowed_origin
        if token:
            headers["X-Anka-Token"] = srv.token
    if cookie:
        headers["Cookie"] = f"{COOKIE}={cookie}"
    payload = None
    if body is not None:
        payload = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
        headers["Content-Length"] = str(len(payload))
    try:
        conn.request(method, path, body=payload, headers=headers)
        response = conn.getresponse()
        return response.status, response.read()
    finally:
        conn.close()


def let_in(srv, role="look", address="10.0.0.5"):
    """A guest through the same steps the page takes: code, then the terminal's yes."""
    code = srv.guests.new_invite(role)
    attempt = srv.guests.attempt(code, address)
    assert attempt.status == "ok"
    outcome, guest = srv.guests.decide(True)
    assert outcome == "granted" and guest is not None
    return attempt.pending.wait(0), guest


def test_a_guest_looks_and_cannot_stop(server):
    cookie, guest = let_in(server, "look")
    assert request(server, "GET", "/api/look", cookie=cookie)[0] == 200
    # The questions of waiting tasks are the owner's: a guest sees none, and answers none.
    assert "answers" not in str(request(server, "GET", "/api/look", cookie=cookie))
    assert (
        request(server, "POST", "/api/stop", cookie=cookie, body={"action": "stop", "id": "x"})[0]
        == 401
    )
    status, _ = request(server, "POST", "/api/suggest", cookie=cookie, body={"text": "more tests"})
    assert status == 403  # Only a write guest may suggest.
    assert request(server, "GET", "/guest/me", cookie=cookie) == (200, b'{"role": "look"}')


def test_a_write_guest_suggests_and_the_owner_sees_it_as_data(server):
    cookie, _guest = let_in(server, "write")
    status, _ = request(
        server, "POST", "/api/suggest", cookie=cookie, body={"text": "run the tests"}
    )
    assert status == 200
    assert [s.text for s in server.guests.suggestions] == ["run the tests"]
    assert server.guests.suggestions[0].guest == _guest.number


def test_the_owners_phone_cookie_is_not_a_guest(server):
    assert server.guests.role_of("anything") is None
    assert server.guests.guest_of(None) is None


def test_an_invite_is_one_use(server):
    code = server.guests.new_invite("look")
    assert server.guests.attempt(code, "10.0.0.5").status == "ok"
    server.guests.decide(True)
    assert server.guests.attempt(code, "10.0.0.6").status == "closed"


def test_five_wrong_codes_end_the_invite(server):
    code = server.guests.new_invite("look")
    for _ in range(MAX_WRONG_CODES - 1):
        assert server.guests.attempt("WRONG", "10.0.0.5").status == "wrong"
    assert server.guests.attempt("WRONG", "10.0.0.5").status == "closed"
    assert server.guests.attempt(code, "10.0.0.5").status == "closed"


def test_an_invite_lapses_after_five_minutes(server):
    code = server.guests.new_invite("look")
    server.clock.now += 301
    assert server.guests.attempt(code, "10.0.0.5").status == "closed"


def test_a_declined_guest_gets_no_cookie(server):
    code = server.guests.new_invite("look")
    attempt = server.guests.attempt(code, "10.0.0.5")
    assert server.guests.decide(False) == ("declined", None)
    assert attempt.pending.wait(0) is None


def test_removing_a_guest_closes_its_page(server):
    cookie, guest = let_in(server, "look")
    assert server.guests.remove(guest.number)
    assert request(server, "GET", "/api/look", cookie=cookie)[0] == 401


def test_at_most_four_guests_and_all_go_when_the_console_ends(server):
    for _ in range(guests_module.MAX_GUESTS):
        let_in(server, "look")
    with pytest.raises(guests_module.GuestError):
        server.guests.new_invite("look")
    server.guests.clear()
    assert server.guests.guests == []


def test_a_suggestion_is_capped_and_an_empty_one_is_refused(server):
    cookie, _guest = let_in(server, "write")
    with pytest.raises(guests_module.GuestError):
        server.guests.suggest(cookie, "   ")
    server.guests.suggest(cookie, "x" * 5000)
    assert len(server.guests.suggestions[0].text) == guests_module.MAX_SUGGESTION_CHARS


def test_the_terminal_lets_a_guest_in_and_lists_and_drops_suggestions(server):
    shown = []
    terminal = PhoneTerminal(server, shown.append)
    terminal.handle("guest write")
    code = next(line for line in shown if "Guest code" in line).split()[2]
    attempt = server.guests.attempt(code, "10.0.0.5")
    terminal.tick()  # The guest's question is shown; "y guest 1" says which question is answered.
    terminal.handle("y guest 1")
    assert attempt.pending.wait(0)  # The guest has its cookie.
    cookie = attempt.pending.wait(0)
    server.guests.suggest(cookie, "Please check the login page")
    shown.clear()
    terminal.handle("suggestions")
    assert any("Please check the login page" in line for line in shown), shown
    shown.clear()
    terminal.handle(f"send {server.guests.suggestions[0].number}")
    assert any("as data and not your words" in line for line in shown)
    assert server.guests.suggestions == []  # Sent on, so it is not kept in the queue.
    shown.clear()
    terminal.handle("guest remove 1")
    assert server.guests.guests == []
