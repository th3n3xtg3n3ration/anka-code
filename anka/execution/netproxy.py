# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A proxy through which sandboxed commands reach only the hosts the user allowed.

Anka starts it on a random loopback port with a password made for one run. It takes CONNECT
requests for port 443 of the hosts in ``sandbox.allowed_hosts`` and nothing else. It resolves the
name itself, refuses any address that is not public, and connects to the very address it checked,
so a second lookup cannot point it somewhere else. Each allowed host is also a way out for data:
a command can send anything to it, and the user is the one who decides which hosts those are.
"""

from __future__ import annotations

import base64
import hmac
import ipaddress
import re
import secrets
import socket
import sys
import threading
import time
from collections import deque
from typing import Callable, Deque, Dict, Iterable, List, Optional, Sequence, Tuple

PORT = 443
MAX_CONNECTIONS = 16
MAX_HEADER_BYTES = 8192
HANDSHAKE_SECONDS = 15.0
# How often a silent tunnel is checked for idleness; the idle limit itself is IDLE_SECONDS.
POLL_SECONDS = 0.5
IDLE_SECONDS = 60.0
PROXY_USER = "anka"
MAX_REFUSALS = 20

_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_HOST = re.compile(rf"(?:\*\.)?{_LABEL}(?:\.{_LABEL})+")

Sockaddr = Tuple[object, ...]
Answer = Tuple[int, int, int, str, Sockaddr]
Resolver = Callable[..., List[Answer]]
Connector = Callable[[Sockaddr, int, float], socket.socket]


def parse_hosts(values: Iterable[object]) -> List[str]:
    """Check the names the user wrote; a bad one is an error, never silently dropped."""
    hosts: List[str] = []
    for value in values:
        name = str(value).strip().lower().rstrip(".")
        if not _HOST.fullmatch(name):
            raise ValueError(f"{value!r} is not a host name such as pypi.org or *.npmjs.org")
        if not re.search(r"[a-z]", name.rsplit(".", 1)[-1]):
            raise ValueError(f"{value!r} is an address, not a host name")
        if name not in hosts:
            hosts.append(name)
    return hosts


class AllowList:
    """Exact names, and ``*.example.com`` for every name below example.com."""

    def __init__(self, hosts: Sequence[str]) -> None:
        self.exact = {name for name in hosts if not name.startswith("*.")}
        self.below = tuple("." + name[2:] for name in hosts if name.startswith("*."))

    def allows(self, host: str) -> bool:
        name = host.lower().rstrip(".")
        return name in self.exact or any(name.endswith(suffix) for suffix in self.below)


def public_address(text: str) -> bool:
    """Whether an address is one the internet owns, not this computer or the local network.

    Addresses wrapped in IPv6 (mapped, 6to4, Teredo) are judged by the IPv4 address inside.
    """
    try:
        address = ipaddress.ip_address(text.split("%", 1)[0])
    except ValueError:
        return False
    return _public(address)


# Ranges refused by name, not left to this Python's tables: the site-local IPv6 range,
# the 6to4 relay anycast, and both NAT64 prefixes, which embed an IPv4 address in an IPv6 one.
REFUSED_NETWORKS = tuple(
    ipaddress.ip_network(text)
    for text in ("fec0::/10", "192.88.99.0/24", "64:ff9b::/96", "64:ff9b:1::/48")
)


def _public(address: ipaddress._BaseAddress) -> bool:
    if any(address in network for network in REFUSED_NETWORKS):
        return False
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return _public(address.ipv4_mapped)
        if address.sixtofour is not None:
            return _public(address.sixtofour)
        if address.teredo is not None:
            server, client = address.teredo
            return _public(server) and _public(client)
        if address.packed[:12] == bytes(12):  # Old IPv4-compatible form, such as ::127.0.0.1.
            return False
    return bool(
        address.is_global
        and not (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_multicast
            or address.is_reserved
            or address.is_unspecified
        )
    )


def _connect(sockaddr: Sockaddr, family: int, timeout: float) -> socket.socket:
    """Connect to the address exactly as it was checked; no name is looked up again."""
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout)
        sock.connect(sockaddr)  # type: ignore[arg-type]
    except OSError:
        sock.close()
        raise
    return sock


def net_unavailable_reason() -> Optional[str]:
    """Why commands cannot reach the network on this system, or None if they can."""
    if sys.platform == "darwin":
        return None
    if sys.platform.startswith("linux"):
        return (
            "network access for commands is not available on Linux yet, so no command can reach "
            "the network there. Use access write, or run the command yourself"
        )
    return (
        "network access for commands is not available on Windows. Use WSL, or run the command "
        "yourself"
    )


class NetProxy:
    """One run's proxy. Use it with ``with`` so that its port closes afterwards."""

    def __init__(
        self,
        hosts: Optional[Sequence[str]],
        resolver: Resolver = socket.getaddrinfo,
        connector: Connector = _connect,
        max_connections: int = MAX_CONNECTIONS,
        idle_seconds: float = IDLE_SECONDS,
        ports: Sequence[int] = (PORT,),
        require_auth: bool = True,
    ) -> None:
        # None: every name is allowed, as the browser needs for the sites it is asked to open;
        # the address of each name is still checked to be public.
        self.allowed: Optional[AllowList] = None if hosts is None else AllowList(hosts)
        self.ports = tuple(ports)
        self.require_auth = require_auth
        self.password = secrets.token_urlsafe(24)
        self._resolver = resolver
        self._connector = connector
        self._idle = idle_seconds
        self._slots = threading.BoundedSemaphore(max_connections)
        self._lock = threading.Lock()
        self._open: set = set()
        self._refusals: Deque[str] = deque(maxlen=MAX_REFUSALS)
        self._listener: Optional[socket.socket] = None
        self.port = 0
        self._closed = threading.Event()

    def __enter__(self) -> "NetProxy":
        self.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.stop()

    def start(self) -> None:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen(MAX_CONNECTIONS)
        # macOS does not wake a blocked accept when the socket closes, so the loop checks.
        listener.settimeout(0.5)
        self._listener = listener
        self.port = listener.getsockname()[1]
        threading.Thread(target=self._accept, name="anka-netproxy", daemon=True).start()

    def stop(self) -> None:
        self._closed.set()
        if self._listener is not None:
            self._listener.close()
        with self._lock:
            open_sockets = list(self._open)
        for sock in open_sockets:
            _close(sock)

    def environment(self) -> Dict[str, str]:
        """Proxy variables for npm, pip, cargo and git; plain HTTP is not proxied."""
        url = f"http://{PROXY_USER}:{self.password}@127.0.0.1:{self.port}"
        return {
            "HTTPS_PROXY": url,
            "https_proxy": url,
            "npm_config_https_proxy": url,
            "npm_config_proxy": url,
            "NO_PROXY": "",
            "no_proxy": "",
        }

    def refusals(self) -> List[str]:
        """What the proxy turned away, for the user; host names only, never the password."""
        with self._lock:
            return list(self._refusals)

    # Serving ------------------------------------------------------------

    def _accept(self) -> None:
        while not self._closed.is_set() and self._listener is not None:
            try:
                client, _ = self._listener.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            if not self._slots.acquire(blocking=False):
                _reply(client, "503 Too Many Connections")
                try:  # Closing with the request unread would reset the connection and lose the reply.
                    client.settimeout(0.2)
                    client.recv(4096)
                except OSError:
                    pass
                _close(client)
                continue
            try:
                worker = threading.Thread(
                    target=self._serve, args=(client,), name="anka-netproxy-serve", daemon=True
                )
                worker.start()
            except RuntimeError:  # No thread to serve it: give the slot and the client back.
                self._slots.release()
                _close(client)

    def _serve(self, client: socket.socket) -> None:
        upstream: Optional[socket.socket] = None
        try:
            self._track(client, True)
            upstream = self._open_tunnel(client)
            if upstream is not None:
                self._track(upstream, True)
                self._relay(client, upstream)
        except OSError:
            pass
        finally:
            for sock in (client, upstream):
                if sock is not None:
                    self._track(sock, False)
                    _close(sock)
            self._slots.release()

    def _track(self, sock: socket.socket, opened: bool) -> None:
        with self._lock:
            if opened:
                self._open.add(sock)
            else:
                self._open.discard(sock)

    def _open_tunnel(self, client: socket.socket) -> Optional[socket.socket]:
        client.settimeout(HANDSHAKE_SECONDS)
        head, extra = _read_head(client)
        if head is None:
            _reply(client, "431 Request Header Fields Too Large")
            return None
        lines = head.decode("iso-8859-1").split("\r\n")
        parts = lines[0].split(" ")
        if len(parts) != 3 or not parts[2].startswith("HTTP/1."):
            _reply(client, "400 Bad Request")
            return None
        if parts[0] != "CONNECT":
            self._refuse("a request that was not CONNECT")
            _reply(client, "405 Only CONNECT is allowed")
            return None
        headers = {}
        for line in lines[1:]:
            name, _, value = line.partition(":")
            headers[name.strip().lower()] = value.strip()
        if self.require_auth and not self._authorized(headers.get("proxy-authorization", "")):
            realm = 'Proxy-Authenticate: Basic realm="anka"'
            self._refuse("a request without the password of this run")
            _reply(client, "407 Proxy Authentication Required", realm)
            return None
        host, port = _target(parts[1])
        if host is None or port is None:
            self._refuse("a target that is not a host name")
            _reply(client, "403 Forbidden")
            return None
        if port not in self.ports:
            self._refuse(f"{host}:{port} (only port {', '.join(map(str, self.ports))} is allowed)")
            _reply(client, "403 Forbidden")
            return None
        if self.allowed is not None and not self.allowed.allows(host):
            self._refuse(f"{host} (not in sandbox.allowed_hosts)")
            _reply(client, "403 Forbidden")
            return None
        checked = self._checked(host, port)
        if checked is None:
            self._refuse(f"{host} (does not resolve to public addresses only)")
            _reply(client, "403 Forbidden")
            return None
        upstream = self._dial(checked)
        if upstream is None:
            _reply(client, "502 Bad Gateway")
            return None
        try:  # A tunnel's answer has no body, so no Content-Length either.
            client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            if extra:
                upstream.sendall(extra)
        except OSError:
            _close(upstream)
            return None
        return upstream

    def _authorized(self, value: str) -> bool:
        scheme, _, encoded = value.partition(" ")
        if scheme.lower() != "basic":
            return False
        try:
            given = base64.b64decode(encoded, validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return False
        expected = f"{PROXY_USER}:{self.password}"
        return hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))

    def _checked(self, host: str, port: int) -> Optional[List[Tuple[int, Sockaddr]]]:
        """Resolve once; every answer must be public, or the request is refused."""
        try:
            answers = self._resolver(host, port, type=socket.SOCK_STREAM)
        except (OSError, UnicodeError):
            return None
        found: List[Tuple[int, Sockaddr]] = []
        for family, _type, _proto, _name, sockaddr in answers:
            if not public_address(str(sockaddr[0])):
                return None
            found.append((family, sockaddr))
        return found or None

    def _dial(self, checked: List[Tuple[int, Sockaddr]]) -> Optional[socket.socket]:
        for family, sockaddr in checked:
            try:
                return self._connector(sockaddr, family, HANDSHAKE_SECONDS)
            except OSError:
                continue
        return None

    def _relay(self, client: socket.socket, upstream: socket.socket) -> None:
        # One clock for both directions: a download with the client silent is not idle.
        quiet = _Quiet()
        for sock in (client, upstream):
            sock.settimeout(POLL_SECONDS)
        other = threading.Thread(
            target=_pump, args=(upstream, client, quiet, self._idle), daemon=True
        )
        other.start()
        _pump(client, upstream, quiet, self._idle)
        other.join()

    def _refuse(self, what: str) -> None:
        """Note a refusal. Before the reply: the command may end as soon as it has that."""
        with self._lock:
            self._refusals.append(what)


def _target(text: str) -> Tuple[Optional[str], Optional[int]]:
    """Split host:port of a CONNECT request; anything that is not a plain name is None."""
    host, sep, port = text.rpartition(":")
    if not sep or not port.isdigit() or not host:
        return None, None
    name = host.lower().rstrip(".")
    return (name, int(port)) if _HOST.fullmatch(name) else (None, None)


def _read_head(client: socket.socket) -> Tuple[Optional[bytes], bytes]:
    buffer = b""
    while b"\r\n\r\n" not in buffer:
        if len(buffer) > MAX_HEADER_BYTES:
            return None, b""
        chunk = client.recv(4096)
        if not chunk:
            return None, b""
        buffer += chunk
    head, _, extra = buffer.partition(b"\r\n\r\n")
    return head, extra


class _Quiet:
    """When data last passed in either direction of a tunnel."""

    def __init__(self) -> None:
        self.last = time.monotonic()

    def touch(self) -> None:
        self.last = time.monotonic()

    def idle_for(self) -> float:
        return time.monotonic() - self.last


def _pump(source: socket.socket, target: socket.socket, quiet: _Quiet, idle: float) -> None:
    """Copy one direction; the tunnel ends after ``idle`` seconds without data either way."""
    try:
        while True:
            try:
                data = source.recv(65536)
            except socket.timeout:
                if quiet.idle_for() >= idle:
                    break
                continue
            if not data:
                break
            quiet.touch()
            _send_all(target, data, quiet, idle)
    except OSError:
        pass
    finally:
        try:
            target.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def _send_all(target: socket.socket, data: bytes, quiet: _Quiet, idle: float) -> None:
    view = memoryview(data)
    while view:
        try:
            sent = target.send(view)
        except socket.timeout:
            if quiet.idle_for() >= idle:
                raise OSError("the tunnel went idle") from None
            continue
        view = view[sent:]
        quiet.touch()


def _reply(client: socket.socket, status: str, extra: str = "") -> None:
    lines = [f"HTTP/1.1 {status}"]
    if extra:
        lines.append(extra)
    lines += ["Content-Length: 0", "", ""]
    try:
        client.sendall("\r\n".join(lines).encode("ascii"))
    except OSError:
        pass


def _close(sock: socket.socket) -> None:
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    try:
        sock.close()
    except OSError:
        pass
