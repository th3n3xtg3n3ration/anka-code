# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The rules of the phone page under test with the real server: what a guest may get, which question
a y answers, the strict pairing behind a tunnel, and the Secure cookie on a public name."""

from __future__ import annotations

import http.client
import json
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from anka.screen import guests as guests_module
from anka.screen import tunnel
from anka.screen.phone import COOKIE, PhoneServer, PhoneTerminal, where


def wait_until(check, seconds: float = 10.0) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.02)
    raise AssertionError("timed out")


@pytest.fixture
def lines(monkeypatch):
    monkeypatch.setenv("ANKA_LANG", "en")
    return []


@pytest.fixture
def server(tmp_path: Path, lines):
    folder = tmp_path / "project"
    folder.mkdir()
    srv = PhoneServer(folder, "127.0.0.1", 0, test_loopback=True, announce=lines.append)
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield srv
    finally:
        tunnel.stop(srv)
        srv.shutdown()
        srv.server_close()


def send(srv, method, path, *, host=None, origin=None, cookie=None, body=None):
    """One request with the page's token; the Host and Origin may name a tunnel's public name."""
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=30)
    headers = {"Host": host or srv.allowed_host}
    if method == "POST":
        headers["Origin"] = origin or srv.allowed_origin
        headers["X-Anka-Token"] = srv.token
    if cookie:
        headers["Cookie"] = f"{COOKIE}={cookie}"
    payload = None
    if body is not None:
        payload = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    try:
        conn.request(method, path, body=payload, headers=headers)
        response = conn.getresponse()
        return response.status, response.getheader("Set-Cookie") or "", response.read()
    finally:
        conn.close()


class FakeProcess:
    def __init__(self) -> None:
        self.stderr = None
        self._ended = threading.Event()

    def terminate(self) -> None:
        self._ended.set()

    def wait(self, timeout=None) -> int:
        self._ended.wait(timeout)
        return 0

    def kill(self) -> None:
        self._ended.set()


def strict_tunnel(srv):
    plan = tunnel.plan("ssh", srv.port, "gpu.local", "phone.example.com")
    tunnel.start(srv, plan, launcher=lambda argv, **kw: FakeProcess())
    return plan


# A guest's view ------------------------------------------------------------------------


def guest_cookie(srv, role="look"):
    code = srv.guests.new_invite(role)
    srv.guests.attempt(code, "10.0.0.5")
    srv.guests.decide(True)
    return srv.guests.guests[-1]


def test_a_guest_gets_the_work_and_nothing_else(server):
    cookie = _join(server, "look")
    # Every route a guest can open, with the guest's cookie: only these answer 200.
    allowed = {
        "/",
        "/guest",
        "/guest/me",
        "/api/texts",
        "/api/look",
        "/manifest.webmanifest",
        "/icon.svg",
        "/offline",
        "/sw.js",
    }
    for path in [
        "/",
        "/guest",
        "/guest/me",
        "/api/texts",
        "/api/look",
        "/api/tasks",
        "/api/conversation",
        "/api/files",
        "/api/settings",
        "/api/approvals",
        "/manifest.webmanifest",
        "/icon.svg",
        "/offline",
        "/sw.js",
        "/pair",
        "/x/../etc/passwd",
        "/api/stop",
        "/api/voice",
    ]:
        status, _, _ = send(server, "GET", path, cookie=cookie)
        if path in allowed:
            assert status == 200, path
        else:
            assert status in (401, 404), (path, status)


def test_the_look_data_holds_only_the_work_fields(server):
    cookie = _join(server, "look")
    status, _, body = send(server, "GET", "/api/look", cookie=cookie)
    assert status == 200
    assert set(json.loads(body)) == {"generated_at", "workspace_name", "runs", "queue", "schedules"}


def test_a_guest_at_the_root_gets_the_guest_page_not_the_owner_page(server):
    cookie = _join(server, "look")
    status, _, body = send(server, "GET", "/", cookie=cookie)
    assert status == 200
    assert b"/guest/join" in body and b"/api/stop" not in body and b"/api/voice" not in body


def test_a_guest_cannot_stop_talk_or_suggest_with_look_only(server):
    cookie = _join(server, "look")
    assert (
        send(server, "POST", "/api/stop", cookie=cookie, body={"action": "queue", "id": ""})[0]
        == 401
    )
    assert send(server, "POST", "/api/voice", cookie=cookie, body=None)[0] == 401
    assert send(server, "POST", "/api/suggest", cookie=cookie, body={"text": "x"})[0] == 403


def _join(srv, role):
    """A guest through the real route: the code, then the terminal's yes."""
    code = srv.guests.new_invite(role)
    result = {}

    def join() -> None:
        status, cookie, _ = send(srv, "POST", "/guest/join", body={"code": code})
        result["status"], result["cookie"] = status, cookie

    thread = threading.Thread(target=join, daemon=True)
    thread.start()
    wait_until(lambda: srv.guests.waiting() is not None)
    srv.guests.decide(True)
    thread.join(5)
    assert result["status"] == 200
    value = result["cookie"].split(";", 1)[0].split("=", 1)[1]
    return value


# The terminal's answers -------------------------------------------------------------------


def test_a_bare_y_refused_while_two_things_wait_and_a_word_answers(server, lines):
    terminal = PhoneTerminal(server, lines.append)
    server.pairing.attempt(server.pairing.code, "10.0.0.5")  # a phone waits
    code = server.guests.new_invite("look")
    server.guests.attempt(code, "10.0.0.6")  # a guest waits
    terminal.tick()
    assert any("Answer with y phone or n phone." in line for line in lines)
    assert any("Answer with y guest 1 or n guest 1." in line for line in lines)
    lines.clear()
    terminal.handle("y")
    assert any(
        "Say which one you answer: y phone / n phone, y guest 1 / n guest 1" in line
        for line in lines
    )
    assert server.pairing.pending is not None and server.guests.waiting() is not None
    lines.clear()
    terminal.handle("y phone")
    assert server.pairing.pending is None
    assert server.guests.waiting() is not None  # the guest is still waiting, untouched
    terminal.handle("n guest 1")
    assert server.guests.waiting() is None


def test_a_bare_y_does_not_answer_a_question_printed_before_another(server, lines):
    terminal = PhoneTerminal(server, lines.append)
    server.pairing.attempt(server.pairing.code, "10.0.0.5")
    terminal.tick()  # the phone's question is the last one printed
    terminal.handle("tunnel ssh gpu.local a.example.com")  # now the tunnel's question is the last
    lines.clear()
    terminal.handle("y")
    assert any("Say which one you answer" in line for line in lines)
    assert server.pairing.pending is not None and server.tunnel is None


def test_a_tunnel_question_carries_its_word(server, lines):
    terminal = PhoneTerminal(server, lines.append)
    terminal.handle("tunnel ssh gpu.local a.example.com")
    assert any("Answer with y tunnel or n tunnel." in line for line in lines)
    assert server.tunnel is None


def test_the_tunnel_program_only_starts_on_its_own_word(server, lines, monkeypatch):
    started = []
    monkeypatch.setattr(tunnel, "start", lambda srv, plan: started.append(plan.program))
    terminal = PhoneTerminal(server, lines.append)
    terminal.handle("tunnel ssh gpu.local a.example.com")
    terminal.handle("y guest 1")  # no such question
    assert started == []
    terminal.handle("y tunnel")
    assert started == ["ssh"]


# Strict pairing behind a tunnel ------------------------------------------------------------


def test_an_invite_made_before_the_tunnel_is_closed_when_it_starts(server, lines):
    code = server.guests.new_invite("look")
    strict_tunnel(server)
    assert server.guests.invite is None
    assert server.guests.attempt(code, "10.0.0.5").status == "closed"
    assert any("guest code was closed" in line for line in lines)


def test_an_invite_made_behind_a_tunnel_is_as_strict_as_the_phone(server):
    strict_tunnel(server)
    code = server.guests.new_invite("look")
    assert server.guests.invite.seconds == 60.0 and server.guests.invite.max_wrong == 1
    assert server.guests.attempt("WRONG", "10.0.0.5").status == "closed"
    assert server.guests.attempt(code, "10.0.0.5").status == "closed"


def test_the_normal_limits_come_back_when_the_tunnel_ends(server):
    strict_tunnel(server)
    tunnel.stop(server)
    code = server.guests.new_invite("look")
    assert server.guests.invite.seconds == 300.0 and server.guests.invite.max_wrong == 5
    assert server.guests.attempt(code, "10.0.0.5").status == "ok"


# The tunnel's output and its end -----------------------------------------------------------


def test_a_tunnel_program_that_writes_a_lot_is_read_to_the_end(server, lines):
    script = (
        "import sys\nsys.stderr.write('x' * 300000 + '\\n')\nsys.stderr.write('the last line\\n')\n"
    )
    the_plan = tunnel.Plan("ssh", [sys.executable, "-c", script], "", "q")
    tunnel.start(server, the_plan)
    wait_until(lambda: server.tunnel is None)  # it ended by itself, after all its output
    assert any("the last line" in line and "ended on its own" in line for line in lines)
    assert server.public_hosts == set()
    assert server.pairing.max_wrong == 5


def test_a_cloudflared_name_is_taken_from_its_log_and_dropped_at_the_end(server):
    script = (
        "import sys, time\n"
        "sys.stderr.write('https://quiet-river-1.trycloudflare.com\\n'); sys.stderr.flush()\n"
        "time.sleep(30)\n"
    )
    tunnel.start(server, tunnel.Plan("cloudflared", [sys.executable, "-c", script], "", "q"))
    wait_until(lambda: "quiet-river-1.trycloudflare.com" in server.public_hosts)
    assert tunnel.stop(server) == "cloudflared"
    assert server.public_hosts == set() and server.tunnel is None


def test_a_stopped_tunnel_says_nothing_more(server, lines):
    strict_tunnel(server)
    lines.clear()
    tunnel.stop(server)
    time.sleep(0.2)
    assert not any("ended on its own" in line for line in lines)


def test_a_tunnel_address_is_said_as_through_the_tunnel(server):
    assert where(server, "127.0.0.1") == "127.0.0.1"
    strict_tunnel(server)
    assert where(server, "127.0.0.1") == "through the tunnel"
    assert where(server, "10.0.0.5") == "10.0.0.5"


# Cookies on the public name ----------------------------------------------------------------


def test_a_cookie_given_through_the_public_name_is_secure(server):
    strict_tunnel(server)
    code = server.guests.new_invite("look")
    result = {}

    def join() -> None:
        status, cookie, _ = send(
            server,
            "POST",
            "/guest/join",
            host="phone.example.com",
            origin="https://phone.example.com",
            body={"code": code},
        )
        result["status"], result["cookie"] = status, cookie

    thread = threading.Thread(target=join, daemon=True)
    thread.start()
    wait_until(lambda: server.guests.waiting() is not None)
    server.guests.decide(True)
    thread.join(5)
    assert result["status"] == 200
    assert "HttpOnly" in result["cookie"] and "SameSite=Strict" in result["cookie"]
    assert "; Secure" in result["cookie"]


def test_a_cookie_on_the_local_address_is_not_marked_secure(server):
    code = server.guests.new_invite("look")
    result = {}

    def join() -> None:
        status, cookie, _ = send(server, "POST", "/guest/join", body={"code": code})
        result["cookie"] = cookie

    thread = threading.Thread(target=join, daemon=True)
    thread.start()
    wait_until(lambda: server.guests.waiting() is not None)
    server.guests.decide(True)
    thread.join(5)
    assert "Secure" not in result["cookie"] and "HttpOnly" in result["cookie"]


# The guest page's script -------------------------------------------------------------------


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed to check the script")
def test_the_guest_page_script_is_valid_and_takes_its_texts_as_json(tmp_path, monkeypatch):
    texts = {
        "title": 'Say "hi" </script> \\ end',
        "join": "Katıl",
        "accepted": "x",
        "refused": "y",
        "wait": "w",
        "work": "w",
        "none": "n",
        "runs": "r",
        "queue": "q",
        "schedules": "s",
        "steps": "st",
        "waiting_col": "a",
        "working_col": "b",
        "done_col": "c",
        "failed_col": "d",
        "suggest_help": "h",
        "suggest": "s",
        "sent": "s",
        "not_sent": "n",
        "gone": "g",
        "join_help": "j",
    }
    monkeypatch.setattr(guests_module, "guest_texts", lambda: texts)
    page = guests_module.guest_page("NONCE", "TOKEN")
    assert "</script> \\\\" not in page.split("<script", 1)[1]  # no raw end tag in the text
    script = page.split('<script nonce="NONCE">', 1)[1].split("</script>", 1)[0]
    path = tmp_path / "guest.js"
    path.write_text(script, encoding="utf-8")
    check = subprocess.run(
        [shutil.which("node"), "--check", str(path)], capture_output=True, text=True
    )
    assert check.returncode == 0, check.stderr
