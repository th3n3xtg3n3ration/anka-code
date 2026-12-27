# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A tunnel the owner names: asked first, stricter pairing while it runs, ended with the console."""

from __future__ import annotations

import http.client
import threading
from pathlib import Path

import pytest

from anka.screen import tunnel
from anka.screen.phone import PhoneServer, PhoneTerminal


class FakeProcess:
    """Runs until terminate(), as a tunnel does; end() makes it end on its own."""

    def __init__(self) -> None:
        self.stopped = False
        self.stderr = None
        self._ended = threading.Event()

    def terminate(self) -> None:
        self.stopped = True
        self._ended.set()

    def wait(self, timeout=None) -> int:
        self._ended.wait(timeout)
        return 0

    def kill(self) -> None:
        self.stopped = True
        self._ended.set()

    def end(self) -> None:
        self._ended.set()


@pytest.fixture
def server(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ANKA_LANG", "en")
    folder = tmp_path / "project"
    folder.mkdir()
    srv = PhoneServer(folder, "127.0.0.1", 0, test_loopback=True)
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield srv
    finally:
        srv.shutdown()
        srv.server_close()


def test_a_tunnel_program_is_only_one_the_owner_names(server):
    with pytest.raises(tunnel.TunnelError):
        tunnel.plan("tailscale", server.port)
    with pytest.raises(tunnel.TunnelError):
        tunnel.plan("ssh", server.port, host="-oProxyCommand=x", public="a.example.com")
    with pytest.raises(tunnel.TunnelError):
        tunnel.plan("ssh", server.port, host="gpu.local", public="not a name")


def test_the_ssh_tunnel_is_batch_mode_and_names_the_host_after_the_dashes(server):
    the_plan = tunnel.plan("ssh", server.port, host="gpu.local", public="Phone.Example.com")
    assert "BatchMode=yes" in the_plan.argv and "StrictHostKeyChecking=yes" in the_plan.argv
    assert the_plan.argv[the_plan.argv.index("--") + 1] == "gpu.local"
    assert "reachable from the internet" in the_plan.question


def test_cloudflared_is_refused_when_it_is_not_installed(server, monkeypatch):
    monkeypatch.setattr(tunnel.shutil, "which", lambda name: None)
    with pytest.raises(tunnel.TunnelError, match="nothing was installed"):
        tunnel.plan("cloudflared", server.port)


def test_nothing_starts_before_the_yes(server):
    shown = []
    terminal = PhoneTerminal(server, shown.append)
    terminal.handle("tunnel ssh gpu.local phone.example.com")
    assert "reachable from the internet" in shown[-1]
    assert server.tunnel is None and server.public_hosts == set()
    terminal.handle("n")
    assert server.tunnel is None


def test_a_yes_starts_it_and_pairing_is_stricter_until_it_ends(server):
    started = []
    process = FakeProcess()

    def launcher(argv, **kwargs):
        started.append(list(argv))
        return process

    shown = []
    terminal = PhoneTerminal(server, shown.append)
    terminal.handle("tunnel ssh gpu.local phone.example.com")
    original = tunnel.start
    tunnel.start = lambda srv, plan: original(srv, plan, launcher=launcher)
    try:
        terminal.tick()
        terminal.handle("y tunnel")
    finally:
        tunnel.start = original
    assert started and "--" in started[0]
    assert "phone.example.com" in server.public_hosts
    assert server.pairing.max_wrong == 1 and server.pairing.seconds == 60.0
    # The public name is let in; any other name is not.
    assert server.host_ok("phone.example.com") and not server.host_ok("evil.example")
    assert server.origin_ok("https://phone.example.com") and not server.origin_ok(
        "https://evil.example"
    )
    code = server.pairing.code
    assert (
        server.pairing.attempt("WRONG", "10.0.0.5").status == "closed"
    )  # One wrong try closes it.
    assert server.pairing.attempt(code, "10.0.0.5").status == "closed"
    tunnel.stop(server)
    assert process.stopped and server.public_hosts == set()
    assert server.pairing.max_wrong == 5 and server.pairing.seconds == 300.0


def test_a_public_name_gets_no_answer_until_the_tunnel_runs(server):
    status, _body = request_host(server, "phone.example.com")
    assert status == 403


def request_host(srv, host):
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
    try:
        conn.request("GET", "/api/texts", headers={"Host": host})
        response = conn.getresponse()
        return response.status, response.read()
    finally:
        conn.close()


def test_the_tunnel_ends_with_the_terminal(server, monkeypatch):
    process = FakeProcess()
    server.tunnel = tunnel.Running(
        tunnel.plan("ssh", server.port, "gpu.local", "a.example.com"), process
    )
    server.public_hosts.add("a.example.com")
    assert tunnel.stop(server) == "ssh"
    assert process.stopped and server.tunnel is None
    assert tunnel.stop(server) is None
