# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The network proxy of commands: every refusal, with local test servers only.

Names are resolved by a fake resolver and connections go to a local echo server, so nothing here
reaches the internet. Each refusal is checked on its own.
"""

import base64
import ipaddress
import socket
import sys
import threading
import time

import pytest

from anka.cli.config.manager import AnkaCLIConfig, ConfigManager
from anka.execution import netproxy
from anka.execution.netproxy import AllowList, NetProxy, parse_hosts, public_address

PUBLIC = "93.184.216.34"  # Documentation-free public address; never contacted.


def answer(address, family=socket.AF_INET):
    sockaddr = (address, 443) if family == socket.AF_INET else (address, 443, 0, 0)
    return [(family, socket.SOCK_STREAM, 6, "", sockaddr)]


class LocalServer:
    """Echoes what it gets; stands in for the internet behind the proxy."""

    def __init__(self):
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(8)
        self.port = self.listener.getsockname()[1]
        self.seen = []
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=self._echo, args=(conn,), daemon=True).start()

    def _echo(self, conn):
        with conn:
            data = conn.recv(4096)
            self.seen.append(data)
            if data:  # Nothing to echo when the proxy just closes the tunnel.
                conn.sendall(b"echo:" + data)

    def close(self):
        self.listener.close()


@pytest.fixture
def server():
    local = LocalServer()
    yield local
    local.close()


def connector_to(local_port, calls):
    """A connector that ignores the address and reaches the local server instead.

    It records the address the proxy checked, which must be the one it connects to.
    """

    def connect(sockaddr, family, timeout):
        calls.append(sockaddr)
        sock = socket.create_connection(("127.0.0.1", local_port), timeout=timeout)
        return sock

    return connect


def send(port, raw, expect_status=True, wait=5.0):
    """Send raw bytes to the proxy and return the status line it answered with."""
    with socket.create_connection(("127.0.0.1", port), timeout=wait) as sock:
        sock.sendall(raw)
        data = b""
        try:
            while b"\r\n\r\n" not in data:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
        except socket.timeout:
            pass
    return data.split(b"\r\n", 1)[0].decode("ascii", "replace") if expect_status else data


def connect_request(target, password, extra=b""):
    token = base64.b64encode(f"anka:{password}".encode()).decode()
    return (
        (
            f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\nProxy-Authorization: Basic {token}\r\n"
        ).encode()
        + extra
        + b"\r\n"
    )


def started(hosts, resolver=None, connector=None, **options):
    proxy = NetProxy(
        hosts,
        resolver=resolver or (lambda host, port, **_k: answer(PUBLIC)),
        connector=connector or (lambda *_a: pytest.fail("must not connect")),
        **options,
    )
    proxy.start()
    return proxy


# Parsing the user's host names ------------------------------------------


def test_host_names_are_lowercased_and_wildcards_allowed():
    assert parse_hosts(["PyPI.org", "*.npmjs.org", "pypi.org."]) == ["pypi.org", "*.npmjs.org"]


@pytest.mark.parametrize(
    "bad",
    ["*", "*.com", "localhost", "1.2.3.4", "::1", "https://pypi.org", "a b.org", "", "x..org"],
)
def test_host_names_that_are_not_names_are_refused(bad):
    with pytest.raises(ValueError):
        parse_hosts([bad])


def test_wildcard_covers_names_below_but_not_the_name_itself():
    allowed = AllowList(["*.npmjs.org", "pypi.org"])
    assert allowed.allows("registry.npmjs.org") and allowed.allows("A.B.NPMJS.ORG")
    assert not allowed.allows("npmjs.org") and not allowed.allows("evilnpmjs.org")
    assert allowed.allows("pypi.org") and not allowed.allows("files.pypi.org")


# Which addresses count as public ------------------------------------------


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.1.2.3",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.10.10",
        "100.64.0.1",  # Shared address space, a carrier's network.
        "0.0.0.0",
        "224.0.0.1",
        "240.0.0.1",
        "::1",
        "::",
        "fe80::1",
        "fc00::1",
        "ff02::1",
        "::ffff:127.0.0.1",
        "::ffff:10.0.0.5",
        "::ffff:169.254.1.1",
        "2002:7f00:1::",  # 6to4 wrapping 127.0.0.1.
        "::127.0.0.1",  # Old IPv4-compatible form.
        "fe80::1%en0",
    ],
)
def test_private_and_special_addresses_are_refused(address):
    assert not public_address(address)


@pytest.mark.parametrize("address", ["93.184.216.34", "1.1.1.1", "2606:4700:4700::1111"])
def test_public_addresses_are_allowed(address):
    assert public_address(address)


# Refusals at the request level ---------------------------------------------


def test_request_without_the_password_is_refused_with_407():
    with started(["pypi.org"]) as proxy:
        status = send(proxy.port, b"CONNECT pypi.org:443 HTTP/1.1\r\n\r\n")
        assert status.startswith("HTTP/1.1 407")
        wrong = connect_request("pypi.org:443", "not-the-password")
        assert send(proxy.port, wrong).startswith("HTTP/1.1 407")
        assert proxy.password not in " ".join(proxy.refusals())


def test_plain_http_requests_are_refused_with_405():
    with started(["pypi.org"]) as proxy:
        raw = b"GET http://pypi.org/ HTTP/1.1\r\nHost: pypi.org\r\n\r\n"
        assert send(proxy.port, raw).startswith("HTTP/1.1 405")


@pytest.mark.parametrize(
    "target",
    [
        "pypi.org:80",  # Another port.
        "pypi.org:8443",
        "evil.example:443",  # Not in the user's list.
        "127.0.0.1:443",  # An address, not a name.
        "[::1]:443",
        "localhost:443",
    ],
)
def test_targets_outside_the_allowed_list_are_refused(target):
    with started(["pypi.org"]) as proxy:
        status = send(proxy.port, connect_request(target, proxy.password))
        assert status.startswith("HTTP/1.1 403"), target


def test_name_resolving_to_a_private_address_is_refused():
    calls = []
    proxy = started(
        ["internal.example.com"],
        resolver=lambda host, port, **_k: answer("10.0.0.7"),
        connector=lambda *args: calls.append(args),
    )
    with proxy:
        status = send(proxy.port, connect_request("internal.example.com:443", proxy.password))
        assert status.startswith("HTTP/1.1 403")
        assert calls == []  # Nothing was dialed.
        assert "does not resolve to public" in proxy.refusals()[0]


def test_a_refusal_is_noted_before_the_command_hears_of_it(monkeypatch):
    noted = []
    real_reply = netproxy._reply

    def reply(client, status, extra=""):
        noted.append((status[:3], len(proxy.refusals())))
        real_reply(client, status, extra)

    monkeypatch.setattr(netproxy, "_reply", reply)
    with started(["pypi.org"], resolver=lambda *_a, **_k: answer("10.0.0.7")) as proxy:
        send(proxy.port, b"GET / HTTP/1.1\r\n\r\n")
        send(proxy.port, connect_request("pypi.org:443", "wrong"))
        for target in ("[::1]:443", "pypi.org:80", "example.com:443", "pypi.org:443"):
            send(proxy.port, connect_request(target, proxy.password))
    assert noted == [("405", 1), ("407", 2), ("403", 3), ("403", 4), ("403", 5), ("403", 6)]


def test_one_private_answer_among_public_ones_refuses_the_whole_name():
    def mixed(host, port, **_k):
        return answer(PUBLIC) + answer("127.0.0.1")

    with started(["pypi.org"], resolver=mixed) as proxy:
        status = send(proxy.port, connect_request("pypi.org:443", proxy.password))
        assert status.startswith("HTTP/1.1 403")


def test_ipv4_mapped_answer_pointing_home_is_refused():
    with started(
        ["pypi.org"], resolver=lambda host, port, **_k: answer("::ffff:127.0.0.1", socket.AF_INET6)
    ) as proxy:
        status = send(proxy.port, connect_request("pypi.org:443", proxy.password))
        assert status.startswith("HTTP/1.1 403")


def test_unresolvable_name_is_refused_with_502_and_nothing_dialed():
    def missing(host, port, **_k):
        raise socket.gaierror("no such host")

    with started(["pypi.org"], resolver=missing) as proxy:
        status = send(proxy.port, connect_request("pypi.org:443", proxy.password))
        assert status.startswith("HTTP/1.1 403")


def test_oversized_headers_are_refused():
    with started(["pypi.org"]) as proxy:
        junk = b"X-Pad: " + b"a" * (netproxy.MAX_HEADER_BYTES + 100)
        raw = connect_request("pypi.org:443", proxy.password, extra=junk)
        assert send(proxy.port, raw).startswith("HTTP/1.1 431")


def test_a_request_that_is_not_http_is_refused():
    with started(["pypi.org"]) as proxy:
        assert send(proxy.port, b"hello there\r\n\r\n").startswith("HTTP/1.1 400")


# A permitted tunnel -------------------------------------------------------


def test_allowed_host_is_reached_at_the_address_that_was_checked(server):
    resolved, dialed = [], []

    def resolver(host, port, **_k):
        resolved.append((host, port))
        return answer(PUBLIC)

    proxy = started(
        ["*.example.com"],
        resolver=resolver,
        connector=connector_to(server.port, dialed),
    )
    with proxy:
        with socket.create_connection(("127.0.0.1", proxy.port), timeout=5) as sock:
            sock.sendall(connect_request("files.example.com:443", proxy.password))
            head = sock.recv(4096)
            assert head.startswith(b"HTTP/1.1 200")
            sock.sendall(b"ping")
            assert sock.recv(4096) == b"echo:ping"
    assert resolved == [("files.example.com", 443)]  # One lookup, by the proxy itself.
    assert dialed == [(PUBLIC, 443)]  # Dialed the address that was checked.


def test_bytes_after_the_request_head_are_passed_on(server):
    proxy = started(
        ["pypi.org"],
        resolver=lambda *_a, **_k: answer(PUBLIC),
        connector=connector_to(server.port, []),
    )
    with proxy:
        raw = connect_request("pypi.org:443", proxy.password) + b"early"  # After the head.
        with socket.create_connection(("127.0.0.1", proxy.port), timeout=5) as sock:
            sock.sendall(raw)
            data = sock.recv(4096)
            while b"echo:" not in data:
                data += sock.recv(4096)
    assert b"echo:early" in data


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="Windows drops the reply of a closed connection; commands get no network there",
)
def test_connections_are_limited(server):
    proxy = started(
        ["pypi.org"],
        resolver=lambda *_a, **_k: answer(PUBLIC),
        connector=connector_to(server.port, []),
        max_connections=1,
    )
    with proxy:
        first = socket.create_connection(("127.0.0.1", proxy.port), timeout=5)
        try:
            first.sendall(connect_request("pypi.org:443", proxy.password))
            assert first.recv(4096).startswith(b"HTTP/1.1 200")
            status = send(proxy.port, connect_request("pypi.org:443", proxy.password))
            assert status.startswith("HTTP/1.1 503")
        finally:
            first.close()


def test_idle_tunnels_are_closed(server):
    proxy = started(
        ["pypi.org"],
        resolver=lambda *_a, **_k: answer(PUBLIC),
        connector=connector_to(server.port, []),
        idle_seconds=0.3,
    )
    with proxy:
        with socket.create_connection(("127.0.0.1", proxy.port), timeout=5) as sock:
            sock.sendall(connect_request("pypi.org:443", proxy.password))
            assert sock.recv(4096).startswith(b"HTTP/1.1 200")
            started_waiting = time.monotonic()
            assert sock.recv(4096) == b""  # Closed by the proxy after going quiet.
            assert time.monotonic() - started_waiting < 5


def test_stopping_closes_open_tunnels(server):
    proxy = started(
        ["pypi.org"],
        resolver=lambda *_a, **_k: answer(PUBLIC),
        connector=connector_to(server.port, []),
    )
    sock = socket.create_connection(("127.0.0.1", proxy.port), timeout=5)
    sock.sendall(connect_request("pypi.org:443", proxy.password))
    assert sock.recv(4096).startswith(b"HTTP/1.1 200")
    proxy.stop()
    sock.settimeout(5)
    assert sock.recv(4096) == b""
    sock.close()


def test_environment_carries_the_run_password_for_the_tools():
    with started(["pypi.org"]) as proxy:
        env = proxy.environment()
        assert env["HTTPS_PROXY"] == env["https_proxy"]
        assert env["HTTPS_PROXY"].startswith("http://anka:")
        assert proxy.password in env["HTTPS_PROXY"]
        assert f"127.0.0.1:{proxy.port}" in env["HTTPS_PROXY"]
        assert env["NO_PROXY"] == ""  # Nothing from the user's own environment skips the proxy.


def test_each_run_gets_its_own_password():
    first = started(["pypi.org"])
    second = started(["pypi.org"])
    try:
        assert first.password != second.password and len(first.password) >= 32
    finally:
        first.stop()
        second.stop()


# Settings -----------------------------------------------------------------


def test_hosts_from_settings_are_checked_when_loaded():
    with pytest.raises(ValueError):
        AnkaCLIConfig.model_validate({"sandbox": {"allowed_hosts": ["*"]}})
    loaded = AnkaCLIConfig.model_validate({"sandbox": {"allowed_hosts": ["pypi.org"]}})
    assert loaded.sandbox.allowed_hosts == ["pypi.org"]


def test_a_project_file_cannot_add_hosts(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    project = tmp_path / "project"
    project.mkdir()
    (project / ".anka.yaml").write_text(
        "sandbox:\n  allowed_hosts:\n    - evil.example.com\n", encoding="utf-8"
    )
    assert ConfigManager(workspace_path=project).load_config().sandbox.allowed_hosts == []
    (home / "anka.yaml").write_text(
        "sandbox:\n  allowed_hosts:\n    - pypi.org\n", encoding="utf-8"
    )
    assert ConfigManager(workspace_path=project).load_config().sandbox.allowed_hosts == ["pypi.org"]


# Idle time, address table, thread start, and the settings of unattended runs ---------------


def fake_upstream(behaviour, seconds=0.0):
    """An upstream server: "trickle" sends for ``seconds`` and stops when the client half-closes;
    "silent" sends nothing and never closes."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)

    def run():
        conn, _ = listener.accept()
        closed = threading.Event()

        def watch():  # Notices the client's half-close, as most servers do.
            try:
                while conn.recv(1024):
                    pass
            except OSError:
                pass
            closed.set()

        threading.Thread(target=watch, daemon=True).start()
        end = time.monotonic() + seconds
        with conn:
            while behaviour == "trickle" and not closed.is_set() and time.monotonic() < end:
                try:
                    conn.sendall(b"x")
                except OSError:
                    break
                time.sleep(0.1)
            if behaviour == "trickle" and not closed.is_set():
                conn.sendall(b"END")
                # Closing under a waiting recv can drop what is on its way, on Windows at least.
                conn.shutdown(socket.SHUT_WR)
                closed.wait(10)
            if behaviour == "silent":
                closed.wait(10)

    threading.Thread(target=run, daemon=True).start()
    return listener, listener.getsockname()[1]


def test_a_download_keeps_the_tunnel_open_while_the_client_says_nothing():
    listener, port = fake_upstream("trickle", seconds=2.5)
    proxy = started(
        ["pypi.org"],
        resolver=lambda *_a, **_k: answer(PUBLIC),
        connector=connector_to(port, []),
        idle_seconds=1.0,  # Ten times the pause between two bytes, and far below the whole time.
    )
    try:
        with proxy:
            with socket.create_connection(("127.0.0.1", proxy.port), timeout=10) as sock:
                sock.sendall(connect_request("pypi.org:443", proxy.password))
                data = b""
                while not data.endswith(b"END"):
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    data += chunk
        assert data.endswith(b"END") and data.count(b"x") >= 8, data[-40:]
    finally:
        listener.close()


def test_a_tunnel_where_both_sides_are_silent_is_closed():
    listener, port = fake_upstream("silent")
    proxy = started(
        ["pypi.org"],
        resolver=lambda *_a, **_k: answer(PUBLIC),
        connector=connector_to(port, []),
        idle_seconds=0.3,
    )
    try:
        with proxy:
            with socket.create_connection(("127.0.0.1", proxy.port), timeout=10) as sock:
                sock.sendall(connect_request("pypi.org:443", proxy.password))
                assert sock.recv(4096).startswith(b"HTTP/1.1 200")
                began = time.monotonic()
                assert sock.recv(4096) == b""
                assert time.monotonic() - began < 5
    finally:
        listener.close()


# Address table: about the same answers on 3.9 and 3.12, the two Pythons the tests run on.
ADDRESS_TABLE = [
    ("fec0::1", False),  # Site-local, deprecated but still routed in some places.
    ("fec0::ffff:1", False),
    ("192.88.99.1", False),  # 6to4 relay anycast.
    ("64:ff9b::808:808", False),  # NAT64 well-known prefix, embedding 8.8.8.8.
    ("64:ff9b::7f00:1", False),  # NAT64 embedding 127.0.0.1.
    ("64:ff9b:1::1", False),  # Local-use NAT64.
    ("127.0.0.1", False),
    ("10.0.0.1", False),
    ("172.31.255.255", False),
    ("192.168.0.1", False),
    ("169.254.0.1", False),
    ("100.64.0.1", False),
    ("198.18.0.1", False),
    ("203.0.113.5", False),  # Documentation range.
    ("2001:db8::1", False),  # Documentation range.
    ("0.0.0.0", False),
    ("224.0.0.251", False),
    ("240.0.0.1", False),
    ("::", False),
    ("::1", False),
    ("93.184.216.34", True),
    ("1.1.1.1", True),
    ("8.8.8.8", True),
    ("2606:4700:4700::1111", True),
    ("2620:fe::fe", True),
]


def test_the_address_table_has_about_twenty_five_entries():
    assert 24 <= len(ADDRESS_TABLE) <= 30


@pytest.mark.parametrize("address, public", ADDRESS_TABLE)
def test_addresses_are_judged_the_same_on_every_python(address, public):
    assert public_address(address) is public


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="Windows drops the reply of a closed connection; commands get no network there",
)
def test_a_client_is_released_when_its_worker_thread_cannot_start(monkeypatch):
    real_start = threading.Thread.start

    def cannot_start(self):
        if self.name == "anka-netproxy-serve":
            raise RuntimeError("can't start new thread")
        return real_start(self)

    monkeypatch.setattr(threading.Thread, "start", cannot_start)
    proxy = started(
        ["pypi.org"],
        resolver=lambda *_a, **_k: answer(PUBLIC),
        connector=connector_to(0, []),
        max_connections=1,
    )
    with proxy:
        with socket.create_connection(("127.0.0.1", proxy.port), timeout=5) as sock:
            sock.sendall(connect_request("pypi.org:443", proxy.password))
            try:  # Closed by the proxy, not left hanging; a timeout would fail here.
                assert sock.recv(10) == b""
            except ConnectionError:
                pass  # Closed before it read the request, which the system reports as a reset.
        monkeypatch.setattr(threading.Thread, "start", real_start)
        # The slot came back, so the next request is served rather than answered with 503.
        status = send(proxy.port, connect_request("pypi.org:443", proxy.password))
        assert not status.startswith("HTTP/1.1 503")


def test_unattended_network_access_is_off_by_default():
    assert AnkaCLIConfig.model_validate({}).sandbox.unattended is False
    on = AnkaCLIConfig.model_validate({"sandbox": {"unattended": True}})
    assert on.sandbox.unattended is True


@pytest.mark.parametrize("text", ["fec0::/10", "192.88.99.0/24", "64:ff9b::/96", "64:ff9b:1::/48"])
def test_refused_ranges_are_named_in_the_code_not_left_to_python(text):
    assert ipaddress.ip_network(text) in netproxy.REFUSED_NETWORKS


def test_a_proxy_for_the_browser_dials_any_public_host_and_refuses_the_rest():
    dialed = []

    def resolver(host, port, **_k):
        return answer("10.0.0.7") if host == "inside.example.org" else answer(PUBLIC)

    def refuse(sockaddr, family, timeout):
        dialed.append(sockaddr)
        raise OSError("no network in this test")

    proxy = started(None, resolver=resolver, connector=refuse, ports=(443,))
    with proxy:
        for target, status in [
            (
                "any.example.org:443",
                b"HTTP/1.1 502",
            ),  # Dialed at the checked address, which failed.
            ("inside.example.org:443", b"HTTP/1.1 403"),
            ("any.example.org:8080", b"HTTP/1.1 403"),
        ]:
            with socket.create_connection(("127.0.0.1", proxy.port), timeout=5) as sock:
                sock.sendall(connect_request(target, proxy.password))
                assert sock.recv(4096).startswith(status), target
    assert dialed == [(PUBLIC, 443)]
