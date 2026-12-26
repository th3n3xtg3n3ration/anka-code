"""
Local HTTP server for `anka screen`.

Security model:
- binds to 127.0.0.1 only;
- every route lives under /<token>/, the token is compared with hmac.compare_digest;
- the Host header must be exactly 127.0.0.1:<port> or localhost:<port> (DNS rebinding);
- GET only, no CORS headers, no cookies, no redirects;
- the routes are a fixed table, so request paths never reach the filesystem.
"""

from __future__ import annotations

import hmac
import json
import secrets
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

from anka.screen.data import ScreenData
from anka.screen.page import SCREEN_PAGE

LOOPBACK_HOST = "127.0.0.1"
API_ROUTES = ("overview", "approvals", "changes", "specs", "sessions")

_SECURITY_HEADERS = (
    (
        "Content-Security-Policy",
        "default-src 'none'; script-src 'unsafe-inline'; "
        "style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; form-action 'none'; "
        "frame-ancestors 'none'",
    ),
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
    ("Cache-Control", "no-store"),
)


def new_token() -> str:
    return secrets.token_urlsafe(24)


class ScreenServer(ThreadingHTTPServer):
    """HTTP server bound to the loopback interface with a per-run access token."""

    daemon_threads = True
    allow_reuse_address = False

    def __init__(
        self,
        workspace: Path,
        port: int = 0,
        token: Optional[str] = None,
        data: Optional[ScreenData] = None,
    ) -> None:
        self.token = token or new_token()
        self.data = data or ScreenData(workspace)
        super().__init__((LOOPBACK_HOST, port), _ScreenHandler)
        self.allowed_hosts = {
            f"{LOOPBACK_HOST}:{self.server_address[1]}",
            f"localhost:{self.server_address[1]}",
        }
        self.api: Dict[str, Callable[[], Dict[str, Any]]] = {
            "overview": self.data.overview,
            "approvals": self.data.approvals,
            "changes": self.data.changes,
            "specs": self.data.specs,
            "sessions": self.data.sessions,
        }

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    def url(self) -> str:
        return f"http://{LOOPBACK_HOST}:{self.port}/{self.token}/"


class _ScreenHandler(BaseHTTPRequestHandler):
    server: ScreenServer  # type: ignore[assignment]
    server_version = "AnkaScreen"
    sys_version = ""

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        if not self._host_allowed():
            self._send(403, "text/plain; charset=utf-8", b"Forbidden\n")
            return
        status, content_type, body = self._route(self.path.split("?", 1)[0].split("#", 1)[0])
        self._send(status, content_type, body)

    def _host_allowed(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        return host in self.server.allowed_hosts

    def _route(self, path: str) -> Tuple[int, str, bytes]:
        if not path.startswith("/"):
            return 404, "text/plain; charset=utf-8", b"Not found\n"
        segments = path[1:].split("/")
        presented = segments[0]
        if not hmac.compare_digest(presented.encode("utf-8"), self.server.token.encode("utf-8")):
            return 401, "text/plain; charset=utf-8", b"Unauthorized\n"
        rest = segments[1:]
        if rest in ([], [""]):
            return 200, "text/html; charset=utf-8", SCREEN_PAGE.encode("utf-8")
        if len(rest) == 2 and rest[0] == "api" and rest[1] in API_ROUTES:
            payload = self.server.api[rest[1]]()
            body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
            return 200, "application/json; charset=utf-8", body
        return 404, "text/plain; charset=utf-8", b"Not found\n"

    def _send(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in _SECURITY_HEADERS:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Request lines contain the token: keep them out of the terminal log.
        return


def _is_free_port(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((LOOPBACK_HOST, port))
        except OSError:
            return False
    return True


def run_screen(workspace: Path, port: int = 0, echo: Callable[[str], None] = print) -> None:
    """Serve the screen until Ctrl+C."""
    if port and not _is_free_port(port):
        raise OSError(f"Port {port} is already in use on {LOOPBACK_HOST}")
    server = ScreenServer(workspace, port=port)
    echo(f"Anka screen for {server.data.workspace}")
    echo(f"Open: {server.url()}")
    echo("Listening on 127.0.0.1 only. Press Ctrl+C to stop.")
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        echo("Anka screen stopped.")


__all__ = ["API_ROUTES", "ScreenServer", "new_token", "run_screen"]
