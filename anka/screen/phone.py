# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
`anka phone`: look at the running work and stop it from a phone on the home network.

It looks and stops. With answers switched on in its terminal, the paired phone may also answer a
waiting task, within the limits of anka/screen/phone_answers.py. It never writes, starts, reads files or shows diffs.

Security model (each rule has a test in tests/unit/test_phone.py):
- its own server class, bound to one private address of this computer: never 0.0.0.0, never a
  public address, never a link-local IPv6 address (it needs an interface name);
- pairing: a code of 8 characters, valid 5 minutes and for 5 wrong tries; the phone gets in
  only after a `y` in this terminal; then a random 256-bit cookie, kept as a hash in memory only;
- the Host header must be exactly the address and port (DNS rebinding); Origin must match on
  every POST; a POST also needs the per-run token;
- the page travels as plain http. On the home network someone else could read it and copy the
  cookie, so it is for use at home only.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import queue
import re
import secrets
import socket
import sqlite3
import sys
import threading
import time
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from anka.cli.language import current as current_language
from anka.cli.language import t
from anka.kernel.store import QUEUED, RUNNING, TaskStore
from anka.screen import app_files, tunnel
from anka.screen.data import COLUMNS, ScreenData
from anka.screen.phone_answers import PhoneAnswers
from anka.screen.phone_page import NONCE_MARK, PHONE_PAGE, TOKEN_MARK
from anka.screen.phone_texts import TEXTS
from anka.screen.phone_writing import PhoneWriting
from anka.screen.privacy import clean_text, redact
from anka.workspace import config_root

COOKIE = "anka_phone"
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # No I, L, O, 0 or 1: nothing to misread.
CODE_LENGTH = 8
CODE_SECONDS = 300.0
MAX_WRONG_CODES = 5
PAIR_WAIT_SECONDS = 90.0
REQUEST_SECONDS = 10.0
MAX_HEADER_BYTES = 8 * 1024
MAX_BODY_BYTES = 2 * 1024
MAX_WRITE_BYTES = 24 * 1024  # 4000 characters of any language, as JSON escapes them.
MAX_DRAIN_BYTES = 64 * 1024
# A recording from the phone: a compressed sound of some minutes, and no more.
MAX_SOUND_UPLOAD = 25 * 1024 * 1024
SOUND_SUFFIXES = {
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/ogg": ".ogg",
    "audio/webm": ".webm",
    "audio/flac": ".flac",
}
MAX_CONNECTIONS = 8
MAX_TASKS_PER_COLUMN = 30
MAX_TASKS_READ = 200
LIFETIME_SECONDS = 12 * 3600.0
TASK_ID = re.compile(r"task-[0-9a-f]{10}")
SCHEDULE_ID = re.compile(r"every-[0-9a-f]{8}")
PATH_LIKE = re.compile(r"(?:[A-Za-z]:\\|/)[^\s'\"`]*[/\\][^\s'\"`]*")
TEXT_TYPE = "text/plain; charset=utf-8"
JSON_TYPE = "application/json; charset=utf-8"
HTML_TYPE = "text/html; charset=utf-8"

_HOME_V4 = tuple(
    ipaddress.ip_network(net)
    for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10")
)
_HOME_V6 = (ipaddress.ip_network("fc00::/7"), ipaddress.ip_network("fe80::/10"))


class PhoneError(Exception):
    """A reason to refuse to start, in words the terminal can show."""


def _T(key: str, **values: Any) -> str:
    return t(TEXTS[key], **values)


# Addresses ------------------------------------------------------------------


def is_home_address(text: str) -> bool:
    """RFC 1918, shared (100.64/10), link-local and IPv6 unique-local addresses only."""
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return False
    networks = _HOME_V4 if address.version == 4 else _HOME_V6
    return any(address in network for network in networks)


def is_bindable(text: str) -> bool:
    """A home address that can be bound as it is: no interface name and not IPv6 link-local."""
    return is_home_address(text) and "%" not in text and not text.lower().startswith("fe80")


def candidate_addresses() -> List[str]:
    """The IPv4 home addresses this computer seems to have, best guess first."""
    found: List[str] = []

    def add(text: str) -> None:
        if is_bindable(text) and ":" not in text and text not in found:
            found.append(text)

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            add(str(info[4][0]))
    except OSError:
        pass
    try:  # Connecting a UDP socket sends nothing; it only asks which address leads out.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("10.255.255.255", 1))
            add(str(probe.getsockname()[0]))
    except OSError:
        pass
    return found


def choose_address(
    requested: Optional[str], candidates: Sequence[str], pick: Callable[[Sequence[str]], int]
) -> str:
    """The address to bind: the one asked for, the only one, or the one picked from several."""
    if requested:
        if not is_bindable(requested):
            if is_home_address(requested) and ":" in requested:
                raise PhoneError(_T("address_link_local_v6"))
            raise PhoneError(_T("address_not_home", address=requested))
        return requested
    if not candidates:
        raise PhoneError(_T("no_address"))
    if len(candidates) == 1:
        return candidates[0]
    return candidates[pick(candidates)]


def check_bind_address(host: str, test_loopback: bool = False) -> None:
    """Refuse every address that is not a home address. Only tests may bind to loopback."""
    if test_loopback and host in ("127.0.0.1", "::1"):
        return
    if not is_bindable(host):
        raise PhoneError(_T("address_not_home", address=host))


# Pairing ----------------------------------------------------------------------


def new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def _normal(code: str) -> bytes:
    """Case, spaces and dashes do not matter: the code is typed on a phone."""
    return "".join(ch for ch in code.upper() if ch not in " -\t").encode("utf-8")


class Pending:
    """A phone that gave the right code and waits for `y` or `n` in the terminal."""

    def __init__(self, address: str) -> None:
        self.address = address
        self.cookie: Optional[str] = None
        self._decided = threading.Event()

    def answer(self, cookie: Optional[str]) -> None:
        self.cookie = cookie
        self._decided.set()

    def wait(self, seconds: float) -> Optional[str]:
        """The cookie when the terminal let the phone in, else None."""
        self._decided.wait(seconds)
        return self.cookie


class Attempt:
    def __init__(self, status: str, pending: Optional[Pending] = None, left: int = 0) -> None:
        self.status = status  # ok, wrong, busy or closed
        self.pending = pending
        self.left = left


class Pairing:
    """One code at a time. It works once, for 5 minutes and for 5 wrong tries."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        # A tunnel to the internet makes these stricter; see anka/screen/tunnel.py.
        self.seconds = CODE_SECONDS
        self.max_wrong = MAX_WRONG_CODES
        self.code = ""
        self.pending: Optional[Pending] = None
        self.notice = ""  # ended or expired: the terminal says so once.
        self._expires = 0.0
        self._wrong = 0
        self._open = False
        self.new_code()

    def new_code(self) -> Optional[str]:
        """A fresh code; None while a phone waits for the terminal's answer."""
        with self._lock:
            if self.pending is not None:
                return None
            self.code = new_code()
            self._expires = self._clock() + self.seconds
            self._wrong = 0
            self._open = True
            self.notice = ""
            return self.code

    def attempt(self, given: str, address: str) -> Attempt:
        with self._lock:
            if self.pending is not None:
                return Attempt("busy")
            if not self._open or self._clock() > self._expires:
                self._close("expired" if self._open else "")
                return Attempt("closed")
            if not hmac.compare_digest(_normal(given), _normal(self.code)):
                self._wrong += 1
                if self._wrong >= self.max_wrong:
                    self._close("ended")
                    return Attempt("closed")
                return Attempt("wrong", left=self.max_wrong - self._wrong)
            self._open = False  # Works once.
            self.pending = Pending(address)
            return Attempt("ok", self.pending)

    def lapse(self) -> None:
        """Close a code whose five minutes are over, even when nobody tried it."""
        with self._lock:
            if self._open and self._clock() > self._expires:
                self._close("expired")

    def _close(self, notice: str) -> None:
        self._open = False
        self.notice = notice or self.notice

    def take(self) -> Optional[Pending]:
        with self._lock:
            pending, self.pending = self.pending, None
            return pending

    def expire(self, pending: Pending) -> bool:
        """The phone stopped waiting: True when it was still waiting and is now forgotten."""
        with self._lock:
            if self.pending is not pending:
                return False
            self.pending = None
            return True


# Data for the page ------------------------------------------------------------


def _roots(workspace: Path) -> List[str]:
    """Folders that must not appear on a phone; the longest first."""
    names = [str(workspace), str(config_root()), str(Path.home())]
    return sorted({name for name in names if name and name != "/"}, key=len, reverse=True)


def _show(value: Any, limit: int, roots: Sequence[str]) -> str:
    """Text for the phone: no control characters, no secrets, no folder names."""
    text = redact(clean_text(str(value or ""), limit * 2))
    for root in roots:
        text = text.replace(root, _T("no_path"))
    return PATH_LIKE.sub(_T("no_path"), text)[:limit]


def look_payload(data: ScreenData, workspace: Path, tasks_path: Path) -> Dict[str, Any]:
    roots = _roots(workspace)
    runs = []
    for run in data.live()["runs"]:
        runs.append(
            {
                "title": _show(run.get("title"), 300, roots),
                "mode": _show(run.get("mode"), 40, roots),
                "started_at": _show(run.get("started_at"), 40, roots),
                "updated_at": _show(run.get("updated_at"), 40, roots),
                "current": _show(run.get("current_label"), 200, roots),
                "plan": [
                    {
                        "step": _show(step.get("step"), 300, roots),
                        "status": _show(step.get("status"), 40, roots),
                    }
                    for step in run.get("plan", [])
                ],
                "waiting": run.get("waiting"),
                "subagents": [
                    {
                        "name": _show(a.get("name"), 40, roots),
                        "status": _show(a.get("status"), 20, roots),
                    }
                    for a in run.get("subagents", [])
                ],
                "changed_count": len(run.get("changed_files", [])),
            }
        )
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "workspace_name": _show(workspace.name or "", 120, roots),
        "runs": runs,
        "queue": _queue(tasks_path, workspace, roots),
        "schedules": _schedules(tasks_path, workspace, roots),
    }


def _queue(path: Path, workspace: Path, roots: Sequence[str]) -> Dict[str, Any]:
    columns: Dict[str, List[Dict[str, Any]]] = {
        "waiting": [],
        "working": [],
        "done": [],
        "failed": [],
    }
    if not path.is_file():
        return {"available": True, "columns": columns}
    try:
        rows = TaskStore.open_read_only(path).list(workspace, limit=MAX_TASKS_READ)
    except (sqlite3.Error, OSError, ValueError, KeyError):
        return {"available": False, "columns": columns}
    for record in reversed(rows):  # Newest first in every column.
        column = COLUMNS.get(record.status, "failed")
        if len(columns[column]) >= MAX_TASKS_PER_COLUMN:
            continue
        validation = record.result.get("validation") if isinstance(record.result, dict) else None
        columns[column].append(
            {
                "id": _show(record.id, 40, roots),
                "description": _show(record.description, 300, roots),
                "status": _show(record.status, 20, roots),
                "attempts": int(record.attempts or 0),
                "error": _show(record.error, 300, roots),
                "test": validation if validation in ("passed", "failed") else "not_run",
            }
        )
    return {"available": True, "columns": columns}


def _schedules(path: Path, workspace: Path, roots: Sequence[str]) -> List[Dict[str, str]]:
    if not path.is_file():
        return []
    try:
        found = TaskStore.open_read_only(path).schedules(workspace)
    except (sqlite3.Error, OSError, ValueError):
        return []
    return [
        {
            "id": _show(item.id, 40, roots),
            "description": _show(item.description, 300, roots),
            "rule": _show(item.rule, 80, roots),
        }
        for item in found
    ]


# Stopping -----------------------------------------------------------------------


def _stop_one(store: TaskStore, workspace: Path, task_id: str) -> Tuple[int, str]:
    """Stop one task the way the console does: the store's own cancel."""
    try:
        record = store.get(task_id)
    except KeyError:
        return 404, _T("not_in_project")
    if record.workspace != str(workspace):
        return 404, _T("not_in_project")
    if record.status not in (QUEUED, RUNNING):
        return 409, _T("already_finished")
    after = store.cancel(task_id)
    state = "stopping" if after.cancel_requested else after.status
    return 200, state


def _stop_queue(store: TaskStore, workspace: Path) -> Tuple[int, List[str]]:
    stopped = []
    for record in store.list(workspace, limit=MAX_TASKS_READ):
        if record.status in (QUEUED, RUNNING):
            store.cancel(record.id)
            stopped.append(record.id)
    return 200, stopped


def stop_schedule(store: TaskStore, workspace: Path, schedule_id: str) -> bool:
    if not any(item.id == schedule_id for item in store.schedules(workspace)):
        return False
    return store.stop_repeating(schedule_id)


# The server ------------------------------------------------------------------------


def _policy(nonce: str = "") -> Tuple[Tuple[str, str], ...]:
    script = f"script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; " if nonce else ""
    return (
        (
            "Content-Security-Policy",
            f"default-src 'none'; {script}connect-src 'self'; img-src 'self'; "
            "manifest-src 'self'; worker-src 'self'; base-uri 'none'; "
            "form-action 'none'; frame-ancestors 'none'",
        ),
        ("X-Content-Type-Options", "nosniff"),
        ("X-Frame-Options", "DENY"),
        ("Referrer-Policy", "no-referrer"),
        ("Cache-Control", "no-store"),
    )


class PhoneServer(ThreadingHTTPServer):
    """The phone's server: one private address, a pairing, one device and a few routes."""

    daemon_threads = True
    allow_reuse_address = False

    def __init__(
        self,
        workspace: Path,
        host: str,
        port: int = 0,
        *,
        test_loopback: bool = False,
        clock: Callable[[], float] = time.monotonic,
        store: Optional[TaskStore] = None,
        data: Optional[ScreenData] = None,
        announce: Callable[[str], None] = lambda line: None,
    ) -> None:
        # test_loopback is for the tests only: the console never passes it.
        check_bind_address(host, test_loopback)
        self.address_family = socket.AF_INET6 if ":" in host else socket.AF_INET
        self.host = host
        self.token = secrets.token_urlsafe(24)
        self.workspace = workspace.expanduser().resolve()
        self.tasks_path = config_root() / "tasks.db"
        self._store = store
        self.data = data or ScreenData(self.workspace)
        self.pairing = Pairing(clock)
        from anka.screen.guests import GuestBook  # Imported here: guests.py uses this module.

        self.guests = GuestBook(clock)
        self.answers = PhoneAnswers(self)  # Asks tunnel_id for the tunnel that runs now.
        self.writing = PhoneWriting(self)
        self.pair_wait = PAIR_WAIT_SECONDS
        self.announce = announce
        self._lock = threading.Lock()
        self._device: Optional[bytes] = None
        self._device_address = ""
        self._slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        try:
            super().__init__((host, port), _PhoneHandler)
        except OSError as exc:
            raise PhoneError(str(exc)) from exc
        self.port = int(self.server_address[1])
        shown = f"[{host}]" if ":" in host else host
        self.allowed_host = f"{shown}:{self.port}".lower()
        self.allowed_origin = f"http://{self.allowed_host}"
        # Public names of a tunnel, added while it runs; nothing else is let in.
        self.public_hosts: set = set()
        self.tunnel = None

    def tunnel_id(self) -> str:
        """The id of the tunnel that runs now, or ""; never something a request can set."""
        running = self.tunnel
        return running.id if running is not None else ""

    def url(self) -> str:
        return f"http://{self.allowed_host}/"

    def host_ok(self, host: str) -> bool:
        return host == self.allowed_host or host in self.public_hosts

    def origin_ok(self, origin: Optional[str]) -> bool:
        if origin == self.allowed_origin:
            return True
        return any(origin == f"https://{name}" for name in self.public_hosts)

    # Connections: a small limit, so that a flood cannot hold every thread.
    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

    # Device ---------------------------------------------------------------------

    @property
    def device_address(self) -> str:
        with self._lock:
            return self._device_address if self._device is not None else ""

    def cookie_ok(self, value: Optional[str]) -> bool:
        if not value:
            return False
        digest = hashlib.sha256(value.encode("utf-8")).digest()
        with self._lock:
            return self._device is not None and hmac.compare_digest(digest, self._device)

    def decide(self, yes: bool) -> Tuple[str, str, str]:
        """The terminal's answer for the phone that waits: (outcome, its address, replaced address)."""
        pending = self.pairing.take()
        if pending is None:
            return "none", "", ""
        if not yes:
            pending.answer(None)
            return "declined", pending.address, ""
        cookie = secrets.token_urlsafe(32)
        with self._lock:
            replaced = self._device_address if self._device is not None else ""
            self._device = hashlib.sha256(cookie.encode("utf-8")).digest()
            self._device_address = pending.address
        pending.answer(cookie)
        return "granted", pending.address, replaced

    def drop_device(self) -> str:
        with self._lock:
            address, self._device, self._device_address = self._device_address, None, ""
        return address

    def forget(self) -> None:
        with self._lock:
            self._device, self._device_address = None, ""

    # Requests -------------------------------------------------------------------

    def look(self) -> Dict[str, Any]:
        return look_payload(self.data, self.workspace, self.tasks_path)

    @property
    def store(self) -> TaskStore:
        """Opened on the first stop, so that looking never creates the queue file."""
        with self._lock:
            if self._store is None:
                self._store = TaskStore(self.tasks_path)
            return self._store

    def stop(self, action: str, target: str) -> Tuple[int, str]:
        if action == "task" and TASK_ID.fullmatch(target):
            code, state = _stop_one(self.store, self.workspace, target)
            if code == 200:
                self._told(action, target, state)
                return 200, _T("stop_done", count=1)
            return code, state
        if action == "queue":
            code, stopped = _stop_queue(self.store, self.workspace)
            self._told("queue", f"{len(stopped)} task(s)", "stopping")
            return code, _T("stop_done", count=len(stopped))
        if action == "schedule" and SCHEDULE_ID.fullmatch(target):
            if not stop_schedule(self.store, self.workspace, target):
                return 404, _T("not_in_project")
            self._told(action, target, "stopped")
            return 200, t("no longer repeated")
        return 400, _T("stop_failed")

    def _told(self, kind: str, id: str, state: str) -> None:
        """Every stop is printed in the terminal, with its time."""
        now = datetime.now().strftime("%H:%M:%S")
        self.announce(_T("terminal_stop", time=now, kind=kind, id=id, state=t(state)))


class _PhoneHandler(BaseHTTPRequestHandler):
    server: PhoneServer  # type: ignore[assignment]
    server_version = "AnkaPhone"
    sys_version = ""
    timeout = REQUEST_SECONDS

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        self._route("GET")

    def do_POST(self) -> None:  # noqa: N802 - stdlib naming
        self._route("POST")

    def send_error(
        self, code: int, message: Optional[str] = None, explain: Optional[str] = None
    ) -> None:
        # The stock page names the server and the reason; a phone needs nothing of that.
        self._reply(code, TEXT_TYPE, f"{HTTPStatus(code).phrase}\n".encode("ascii"))

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _route(self, method: str) -> None:
        path = self.path.split("?", 1)[0].split("#", 1)[0]
        if not self._host_ok():
            return self._reply(403, TEXT_TYPE, b"Forbidden\n")
        if (
            sum(len(name) + len(str(value)) for name, value in self.headers.items())
            > MAX_HEADER_BYTES
        ):
            return self._reply(431, TEXT_TYPE, b"Request header fields too large\n")
        if method == "GET":
            return self._get(path)
        if not self.server.origin_ok(self.headers.get("Origin")) or not hmac.compare_digest(
            (self.headers.get("X-Anka-Token") or "").encode("utf-8"),
            self.server.token.encode("utf-8"),
        ):
            return self._reply(403, TEXT_TYPE, b"Forbidden\n")
        return self._post(path)

    def _host_ok(self) -> bool:
        return self.server.host_ok((self.headers.get("Host") or "").strip().lower())

    def _cookie(self) -> Optional[str]:
        for part in (self.headers.get("Cookie") or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == COOKIE:
                return value
        return None

    def _paired(self) -> bool:
        """The phone of the owner, only: the routes that change or stop anything need this."""
        return self.server.cookie_ok(self._cookie())

    def _looks(self) -> bool:
        """The owner's phone or a guest: both may look at the work, and only these may."""
        return self._paired() or self.server.guests.role_of(self._cookie()) is not None

    def _get(self, path: str) -> None:
        if path == "/":
            if self.server.guests.role_of(self._cookie()) is not None:
                return self._guest(nonce=secrets.token_urlsafe(18))
            nonce = secrets.token_urlsafe(18)
            page = PHONE_PAGE.replace(NONCE_MARK, nonce).replace(TOKEN_MARK, self.server.token)
            return self._reply(200, HTML_TYPE, page.encode("utf-8"), nonce=nonce)
        if path == "/api/texts":
            return self._json(200, {"lang": current_language(), "texts": {k: _T(k) for k in TEXTS}})
        if path == "/guest":
            return self._guest(nonce=secrets.token_urlsafe(18))
        if path == "/guest/me":
            role = self.server.guests.role_of(self._cookie())
            if role is None:
                return self._json(401, {"error": "unpaired"})
            return self._json(200, {"role": role})
        if path == "/api/look":
            if not self._looks():
                return self._json(401, {"error": "unpaired"})
            payload = self.server.look()
            if self._paired():  # A guest sees the work, never the questions.
                payload["answers"] = self.server.answers.listing()
                payload["writing"] = self.server.writing.listing()
            return self._json(200, payload)
        found = app_files.file_for(path)
        if found is not None:
            return self._reply(200, found[0], found[1])
        return self._reply(404, TEXT_TYPE, b"Not found\n")

    def _guest(self, nonce: str) -> None:
        """The guest page: the code box, then the work read only. Nothing else is served to a guest."""
        from anka.screen.guests import guest_page

        page = guest_page(nonce, self.server.token)
        self._reply(200, HTML_TYPE, page.encode("utf-8"), nonce=nonce)

    def _post(self, path: str) -> None:
        if path == "/pair":
            return self._pair()
        if path == "/api/voice":
            if not self._paired():
                return self._json(401, {"error": "unpaired"})
            return self._voice()
        if path == "/guest/join":
            return self._guest_join()
        if path == "/api/suggest":
            body = self._body()
            text = body.get("text") if body else None
            if not isinstance(text, str) or len(text) > 4 * 1024:
                return self._json(400, {"error": "bad"})
            from anka.screen.guests import GuestError  # Imported here: guests.py uses this module.

            try:
                self.server.guests.suggest(self._cookie(), text)
            except GuestError as exc:
                return self._json(403, {"error": str(exc)})
            return self._json(200, {"ok": True})
        if path == "/api/answer":
            if not self._paired():
                return self._json(401, {"error": "unpaired"})
            body = self._body()
            if body is None:
                return self._json(400, {"error": "bad"})
            code, message = self.server.answers.answer(body)
            return self._json(code, {"message": message})
        if path == "/api/write":
            if not self._paired():  # Owner's phone only: a guest suggests, as before.
                return self._json(401, {"error": "unpaired"})
            body = self._body(limit=MAX_WRITE_BYTES)
            if body is None:
                return self._json(400, {"error": "bad"})
            code, message = self.server.writing.send(body)
            return self._json(code, {"message": message})
        if path == "/api/stop":
            if not self._paired():
                return self._json(401, {"error": "unpaired"})
            body = self._body()
            if body is None:
                return self._json(400, {"error": "bad"})
            code, message = self.server.stop(str(body.get("action", "")), str(body.get("id", "")))
            return self._json(code, {"message": message})
        return self._reply(404, TEXT_TYPE, b"Not found\n")

    def _voice(self) -> None:
        """A recording of the phone becomes words here; the sound is not kept."""
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            return self._json(400, {"error": "bad"})
        if length <= 0:
            return self._json(400, {"error": "bad"})
        if length > MAX_SOUND_UPLOAD:
            self.rfile.read(min(length, MAX_DRAIN_BYTES))
            return self._json(413, {"message": _T("voice_too_big")})
        data = self.rfile.read(length)
        kind = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        # Imported here: the phone server does not need the speech programs to start.
        from anka.cli.config import ConfigManager
        from anka.voice.desk import DeskVoice
        from anka.voice.engines import VoiceError

        try:
            words = DeskVoice().heard_file(
                data,
                "speech" + SOUND_SUFFIXES.get(kind, ".wav"),
                ConfigManager().load_config().voice,
            )
        except VoiceError as exc:
            return self._json(422, {"message": str(exc)})
        self._json(200, {"text": words})

    def _guest_join(self) -> None:
        """A guest's code: the same rules as the phone's pairing, and the terminal says yes."""
        body = self._body()
        code = body.get("code") if body else None
        if not isinstance(code, str) or len(code) > 32:
            return self._json(400, {"error": "bad"})
        attempt = self.server.guests.attempt(code, self.client_address[0])
        if attempt.status == "wrong":
            return self._json(403, {"reason": "wrong", "left": attempt.left})
        if attempt.status == "busy":
            return self._json(409, {"reason": "busy"})
        if attempt.status != "ok" or attempt.pending is None:
            return self._json(410, {"reason": "closed"})
        pending = attempt.pending
        cookie = pending.wait(self.server.pair_wait)
        if cookie is None:
            self.server.guests.expire(pending)
            return self._json(403, {"reason": "declined"})
        self._json(200, {"ok": True}, cookie=cookie)

    def _pair(self) -> None:
        body = self._body()
        code = body.get("code") if body else None
        if not isinstance(code, str) or len(code) > 32:
            return self._json(400, {"error": "bad"})
        attempt = self.server.pairing.attempt(code, self.client_address[0])
        if attempt.status == "wrong":
            return self._json(
                403, {"reason": "wrong", "message": _T("pair_wrong", left=attempt.left)}
            )
        if attempt.status == "busy":
            return self._json(409, {"reason": "busy", "message": _T("pair_waiting")})
        if attempt.status != "ok" or attempt.pending is None:
            return self._json(410, {"reason": "closed", "message": _T("pair_closed")})
        pending = attempt.pending
        cookie = pending.wait(self.server.pair_wait)
        if cookie is None and self.server.pairing.expire(pending):
            return self._json(408, {"reason": "timeout", "message": _T("pair_timeout")})
        if cookie is None:
            cookie = pending.wait(1.0)  # The terminal answered just now.
        if cookie is None:
            return self._json(403, {"reason": "declined", "message": _T("pair_declined")})
        self._json(200, {"ok": True, "message": _T("pair_done")}, cookie=cookie)

    def _body(self, limit: int = MAX_BODY_BYTES) -> Optional[Dict[str, Any]]:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            return None
        if length < 0:
            return None
        try:
            if length > limit:  # Read and thrown away, so that the reply can be read.
                self.rfile.read(min(length, MAX_DRAIN_BYTES))
                return None
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _json(self, status: int, payload: Dict[str, Any], cookie: Optional[str] = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._reply(status, JSON_TYPE, body, cookie=cookie)

    def _reply(
        self,
        status: int,
        content_type: str,
        body: bytes,
        cookie: Optional[str] = None,
        nonce: str = "",
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in _policy(nonce):
            self.send_header(name, value)
        if cookie:
            # Through a tunnel's public name the cookie is Secure as well: it travels over https only.
            host = (self.headers.get("Host") or "").strip().lower()
            secure = "; Secure" if host in self.server.public_hosts else ""
            self.send_header(
                "Set-Cookie",
                f"{COOKIE}={cookie}; Path=/; HttpOnly; SameSite=Strict{secure}",
            )
        self.end_headers()
        self.wfile.write(body)


# The terminal ----------------------------------------------------------------------


_ANSWER = re.compile(r"([yn])(?: (phone|tunnel|guest \d+))?")


def where(server: "PhoneServer", address: str) -> str:
    """Behind a tunnel every address is this computer's own: say so, not 127.0.0.1."""
    if server.tunnel is not None and address in ("127.0.0.1", "::1"):
        return t("through the tunnel")
    return address


class PhoneTerminal:
    """Reads the terminal's lines: y, n, d, c, q. Each answer is printed with its time."""

    def __init__(self, server: PhoneServer, echo: Callable[[str], None]) -> None:
        self.server = server
        self.echo = echo
        self._shown: Dict[str, object] = {}  # word -> key of the question last printed
        self._last = ""  # the word of the question printed last: a bare y answers it
        self._tunnel_plan = None  # A tunnel the owner has named and not yet said yes to.

    def tick(self) -> None:
        """Show each question that waits, and say when a code ended."""
        pairing = self.server.pairing
        pairing.lapse()
        self._show_waiting()
        notice, pairing.notice = pairing.notice, ""
        if notice == "ended":
            self.echo(_T("terminal_ended", tries=MAX_WRONG_CODES))
        elif notice == "expired":
            self.echo(_T("terminal_expired"))

    def _waiting(self) -> List[Tuple[str, object, str]]:
        """(word, key, text) for each question that waits for y or n, in the order asked."""
        found: List[Tuple[str, object, str]] = []
        pending = self.server.pairing.pending
        if pending is not None:
            address = where(self.server, pending.address)
            old = self.server.device_address
            text = (
                _T("terminal_ask_replace", address=address, old=old)
                if old
                else _T("terminal_ask", address=address)
            )
            found.append(("phone", id(pending), text))
        guest = self.server.guests.waiting()
        if guest is not None:
            number, guest_pending = guest
            address = where(self.server, guest_pending.address)
            text = t("Guest {number} asks to join from {address}.", number=number, address=address)
            found.append((f"guest {number}", id(guest_pending), text))
        if self._tunnel_plan is not None:
            found.append(("tunnel", id(self._tunnel_plan), self._tunnel_plan.question))
        return found

    def _show_waiting(self) -> None:
        """Print each question once; the last one printed is the one a bare y answers."""
        waiting = self._waiting()
        for word, key, text in waiting:
            if self._shown.get(word) != key:
                self._shown[word] = key
                self._last = word
                self.echo(text + " " + t("Answer with y {word} or n {word}.", word=word))
        self._shown = {word: key for word, key, _ in waiting}

    def handle(self, line: str) -> bool:
        """Act on one line; False means quit."""
        command = " ".join(line.strip().lower().split())
        if command == "q":
            return False
        if command.startswith("tunnel"):
            self._tunnel(line.strip())
            return True
        answer = _ANSWER.fullmatch(command)
        if answer is not None:
            self._answer(answer.group(1) == "y", answer.group(2))
        elif command.split()[:1] == ["answers"] and command.split()[1:] in (
            ["on"],
            ["off"],
            ["on", "tunnel"],
        ):
            key = self.server.answers.switch(" ".join(command.split()[1:]))
            self.echo(_T(key))
        elif command.split()[:1] == ["writing"] and command.split()[1:] in (
            ["on"],
            ["off"],
            ["on", "tunnel"],
        ):
            key = self.server.writing.switch(" ".join(command.split()[1:]))
            self.echo(_T(key))
        elif command == "d":
            address = self.server.drop_device()
            self.echo(
                _T("terminal_dropped", address=address) if address else _T("terminal_no_device")
            )
        elif command == "c":
            code = self.server.pairing.new_code()
            if code is None:
                self.echo(_T("terminal_busy"))
            else:
                self.echo(_T("terminal_new_code", code=code))
        elif command == "guests":
            self._list_guests()
        elif command in ("guest look", "guest write"):
            from anka.screen.guests import GuestError  # Imported here: guests.py uses this module.

            try:
                code = self.server.guests.new_invite(command.split()[1])
            except GuestError as exc:
                self.echo(str(exc))
            else:
                self.echo(
                    t(
                        "Guest code {code} at {url}: one use, five minutes; the guest answers it on the page",
                        code=code,
                        url=where(self.server, self.server.url()),
                    )
                )
        elif command.startswith("guest remove "):
            number = command.rsplit(" ", 1)[1]
            gone = number.isdigit() and self.server.guests.remove(int(number))
            self.echo(
                t("The guest is removed; its page is closed")
                if gone
                else t("There is no guest {number}", number=number)
            )
        elif command == "suggestions":
            self._list_suggestions()
        elif command.startswith(("send ", "drop ")):
            action, _, number = command.partition(" ")
            self._suggestion(action, number.strip())
        elif command:
            self.echo(_T("terminal_help"))
        return True

    def _answer(self, yes: bool, word: Optional[str]) -> None:
        """y or n; with more than one question waiting, the word of the question says which."""
        waiting = self._waiting()
        if not waiting:
            self.echo(_T("terminal_no_pending"))
            return
        words = [item[0] for item in waiting]
        if word is None:
            if len(waiting) != 1 or words[0] != self._last:
                choices = ", ".join(f"y {w} / n {w}" for w in words)
                self.echo(t("Say which one you answer: {choices}", choices=choices))
                return
            word = words[0]
        if word not in words:
            self.echo(t("There is no question {word} waiting", word=word))
            return
        if word == "phone":
            self._answer_phone(yes)
        elif word == "tunnel":
            self._answer_tunnel(yes)
        else:
            self._answer_guest(yes)

    def _answer_phone(self, yes: bool) -> None:
        outcome, address, replaced = self.server.decide(yes)
        if outcome == "declined":
            self.echo(_T("terminal_declined", address=where(self.server, address)))
        elif outcome == "granted":
            if replaced:
                self.echo(_T("terminal_dropped", address=replaced))
            self.echo(_T("terminal_granted", address=where(self.server, address)))

    def _answer_tunnel(self, yes: bool) -> None:
        the_plan, self._tunnel_plan = self._tunnel_plan, None
        if not yes:
            self.echo(t("No tunnel was started."))
            return
        try:
            tunnel.start(self.server, the_plan)
        except tunnel.TunnelError as exc:
            self.echo(str(exc))
        else:
            self.echo(
                t(
                    "The tunnel {program} runs; the page is reachable from the internet while it does.",
                    program=the_plan.program,
                )
            )

    def _answer_guest(self, yes: bool) -> None:
        granted, guest = self.server.guests.decide(yes)
        if granted == "granted" and guest is not None:
            self.echo(
                t(
                    "A guest is in, {role} only: guest {number} from {address}",
                    role=guest.role,
                    number=guest.number,
                    address=where(self.server, guest.address),
                )
            )
        elif granted == "declined":
            self.echo(t("A guest was kept out"))

    def _tunnel(self, line: str) -> None:
        """tunnel ssh HOST PUBLIC-NAME | tunnel cloudflared | tunnel off: asks before it starts."""
        words = line.split()
        if words[1:] == ["off"]:
            ended = tunnel.stop(self.server)
            self.echo(
                t("The tunnel {program} is ended.", program=ended)
                if ended
                else t("No tunnel runs.")
            )
            return
        try:
            if len(words) < 2 or words[1].lower() not in tunnel.PROGRAMS:
                raise tunnel.TunnelError(t("Only ssh or cloudflared can be used as a tunnel"))
            host = words[2] if len(words) > 2 and words[1].lower() == "ssh" else ""
            public = words[3] if len(words) > 3 and words[1].lower() == "ssh" else ""
            self._tunnel_plan = tunnel.plan(words[1].lower(), self.server.port, host, public)
        except tunnel.TunnelError as exc:
            self.echo(str(exc))
            return
        self._show_waiting()

    def _list_guests(self) -> None:
        guests = self.server.guests.guests
        if not guests:
            self.echo(t("No guest is in."))
        for guest in guests:
            self.echo(
                t(
                    "guest {number}: {role} from {address}",
                    number=guest.number,
                    role=guest.role,
                    address=guest.address,
                )
            )

    def _list_suggestions(self) -> None:
        if not self.server.guests.suggestions:
            self.echo(t("No suggestion from a guest."))
        for item in self.server.guests.suggestions:
            self.echo(
                t(
                    "suggestion {number} from guest {guest}: {text}",
                    number=item.number,
                    guest=item.guest,
                    text=item.text,
                )
            )

    def _suggestion(self, action: str, number: str) -> None:
        """Shown as data, with its guest's name, for the owner to copy; never passed on by itself."""
        found = [s for s in self.server.guests.suggestions if str(s.number) == number]
        if not found:
            self.echo(t("There is no suggestion {number}", number=number))
            return
        item = found[0]
        if action == "send":
            self.echo(
                t(
                    "From guest {guest}, as data and not your words: {text}",
                    guest=item.guest,
                    text=item.text,
                )
            )
        self.server.guests.drop_suggestion(item.number)


def _stdin_lines() -> "queue.Queue[Optional[str]]":
    incoming: "queue.Queue[Optional[str]]" = queue.Queue()

    def read() -> None:
        for line in sys.stdin:
            incoming.put(line)
        incoming.put(None)

    threading.Thread(target=read, daemon=True).start()
    return incoming


def run_phone(
    workspace: Path,
    host: str,
    port: int = 0,
    *,
    echo: Callable[[str], None] = print,
    lines: Optional["queue.Queue[Optional[str]]"] = None,
    lifetime: float = LIFETIME_SECONDS,
    clock: Callable[[], float] = time.monotonic,
    test_loopback: bool = False,
) -> None:
    """Serve until `q`, Ctrl+C, the end of the input or the lifetime (12 hours)."""
    server = PhoneServer(
        workspace, host, port, test_loopback=test_loopback, clock=clock, announce=echo
    )
    terminal = PhoneTerminal(server, echo)
    echo(_T("terminal_started", url=server.url()))
    echo(_T("terminal_code", code=server.pairing.code))
    echo(_T("terminal_plain"))
    echo(_T("terminal_help"))
    incoming = lines if lines is not None else _stdin_lines()
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.25}, daemon=True
    )
    thread.start()
    deadline = clock() + lifetime
    try:
        while True:
            if clock() >= deadline:
                echo(_T("terminal_timeout_hours"))
                break
            terminal.tick()
            try:
                line = incoming.get(timeout=0.25)
            except queue.Empty:
                continue
            if line is None:
                echo(_T("no_stdin"))
                break
            if not terminal.handle(line):
                break
    except KeyboardInterrupt:
        pass
    finally:
        tunnel.stop(server)  # The tunnel and its names end with the console.
        server.guests.clear()  # All guests go when the console ends.
        server.shutdown()
        server.server_close()
        server.forget()
        thread.join(timeout=5)
        echo(_T("terminal_stopped"))
