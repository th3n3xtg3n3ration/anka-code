# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The server of a web project, found without a model: which command starts it, and where it answers.

The files of the project say it: the scripts of package.json (by the lock file's package manager),
a Django, Flask, FastAPI, Rails or PHP project, or else a folder with an index.html, which Anka's
own small file server shows on this computer. A usual port is taken when another program has it,
so a free one is asked for. The address is the one the server prints, when it prints one; a server
that prints none is asked for at its port. Nothing here runs a program: starting it is up to the
caller, after the user's yes (see tools.Toolbox.start_site).
"""

from __future__ import annotations

import hashlib
import http.server
import json
import mimetypes
import re
import shutil
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import unquote, urlsplit

from anka.agent import pages
from anka.private_files import is_private, patterns_for

# The scripts of package.json that start a development server, in the order they are preferred.
SCRIPTS = ("dev", "start", "preview")
# The lock file names the package manager; without one, npm.
LOCK_FILES = (
    ("pnpm-lock.yaml", "pnpm"),
    ("yarn.lock", "yarn"),
    ("bun.lockb", "bun"),
    ("bun.lock", "bun"),
)
DEFAULT_PORT = {"npm": 3000, "vite": 5173, "django": 8000, "flask": 5000, "fastapi": 8000}
ADDRESS = re.compile(r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(?::\d+)?(?:/\S*)?")
MAX_JSON = 200_000
ANSWER_SECONDS = 2.0


@dataclass(frozen=True)
class Plan:
    """What starts a web project's server, and why it is this one."""

    kind: str  # npm, django, flask, fastapi, rails, php, or static (Anka's own file server)
    command: str  # The shell command; empty for static
    port: Optional[int]  # The port asked for, when the command takes one
    script: str  # The file whose text decides the command: its digest keeps a yes
    reason: str  # In a few plain words, for the user

    def digest(self, root: Path) -> str:
        """Changes when the kind or the file that names the command changes; a yes is kept by it.

        The port is left out: a free port that differs is no new program.
        """
        body = self.kind
        if self.script and (root / self.script).is_file():
            try:
                body += (root / self.script).read_text(encoding="utf-8", errors="replace")
            except OSError:
                body += "?"
        return hashlib.sha256(body.encode("utf-8", "replace")).hexdigest()[:16]


def free_port(preferred: int) -> int:
    """The preferred port when nothing has it, else a port the system picks (on 127.0.0.1)."""
    for port in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
            return int(probe.getsockname()[1])
    raise OSError("no port is free on this computer")


def _json(path: Path) -> Dict[str, Any]:
    try:
        if path.stat().st_size > MAX_JSON:
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _python() -> str:
    return "python" if sys.platform == "win32" else "python3"


def _text(path: Path) -> str:
    try:
        if path.is_file() and path.stat().st_size <= MAX_JSON:
            return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        pass
    return ""


def _manager(root: Path) -> str:
    for name, manager in LOCK_FILES:
        if (root / name).is_file():
            return manager
    return "npm"


def _npm(root: Path) -> Optional[Plan]:
    package = _json(root / "package.json")
    scripts = package.get("scripts")
    if not isinstance(scripts, dict):
        return None
    script = next((name for name in SCRIPTS if isinstance(scripts.get(name), str)), "")
    if not script:
        return None
    manager = _manager(root)
    text = str(scripts[script])
    deps = {**(package.get("dependencies") or {}), **(package.get("devDependencies") or {})}
    vite = "vite" in text or "vite" in deps
    kind = "vite" if vite else "npm"
    # Vite and Next take a port on the command line; another server takes the printed address.
    takes_port = vite or "next" in text or "next" in deps
    port = free_port(DEFAULT_PORT["vite" if vite else "npm"]) if takes_port else None
    command = f"{manager} run {script}"
    if port is not None:
        command += (" -- --port " if manager != "yarn" else " --port ") + str(port)
    return Plan(
        kind,
        command,
        port,
        "package.json",
        f"the '{script}' script of package.json, run with {manager}",
    )


def _python_app(root: Path) -> Optional[Plan]:
    if (root / "manage.py").is_file():
        port = free_port(DEFAULT_PORT["django"])
        command = f"{_python()} manage.py runserver 127.0.0.1:{port}"
        return Plan("django", command, port, "manage.py", "a Django project (manage.py)")
    app = _text(root / "app.py")
    if re.search(r"^\s*(from|import) flask\b", app, re.MULTILINE):
        port = free_port(DEFAULT_PORT["flask"])
        command = f"{_python()} -m flask --app app run --host 127.0.0.1 --port {port}"
        return Plan("flask", command, port, "app.py", "a Flask app (app.py)")
    main = _text(root / "main.py")
    if re.search(r"^\s*from fastapi import|^\s*import fastapi\b", main, re.MULTILINE):
        port = free_port(DEFAULT_PORT["fastapi"])
        command = f"{_python()} -m uvicorn main:app --host 127.0.0.1 --port {port}"
        return Plan("fastapi", command, port, "main.py", "a FastAPI app (main.py)")
    return None


def _rails(root: Path) -> Optional[Plan]:
    if not (root / "bin" / "rails").is_file() or not (root / "Gemfile").is_file():
        return None
    port = free_port(DEFAULT_PORT["npm"])
    command = f"bin/rails server -b 127.0.0.1 -p {port}"
    return Plan("rails", command, port, "Gemfile", "a Rails project (bin/rails)")


def _php(root: Path) -> Optional[Plan]:
    if shutil.which("php") is None:
        return None
    if (root / "public" / "index.php").is_file():
        folder = " -t public"
    elif (root / "index.php").is_file():
        folder = ""
    else:
        return None
    port = free_port(DEFAULT_PORT["npm"])
    command = f"php -S 127.0.0.1:{port}{folder}"
    return Plan("php", command, port, "", "a PHP project, served by php -S")


def _static(root: Path) -> Optional[Plan]:
    """A folder with an index page: Anka's own file server shows it, and runs no code of it."""
    if not (root / "index.html").is_file():
        return None
    return Plan("static", "", None, "", "a folder of web pages with an index.html")


def find(root: Path) -> Optional[Plan]:
    """The server of this project, or None when there is none to start. Nothing is run here."""
    for look in (_npm, _python_app, _rails, _php, _static):
        plan = look(root)
        if plan is not None:
            return plan
    return None


def address_in(text: str) -> Optional[str]:
    """The base address on this computer that a server printed; 0.0.0.0 is told as 127.0.0.1."""
    for found in ADDRESS.finditer(text):
        address = found.group(0).replace("0.0.0.0", "127.0.0.1")
        parts = urlsplit(address)
        if pages.is_local(parts.hostname):
            return f"{parts.scheme}://{parts.netloc}"
    return None


def answers(url: str, seconds: float = ANSWER_SECONDS) -> bool:
    """Whether something answers at this address on this computer; no proxy is asked."""
    if not pages.is_local(urlsplit(url).hostname):
        return False
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=seconds) as reply:
            reply.read(1)
        return True
    except urllib.error.HTTPError:
        return True  # It answered, with an error page: the server runs.
    except (urllib.error.URLError, OSError, ValueError):
        return False


def wait_for_answer(
    url: str, limit: float, alive: Callable[[], bool], clock: Callable[[], float] = time.monotonic
) -> bool:
    """Ask until the address answers, the server ends, or the time is up."""
    deadline = clock() + limit
    while clock() < deadline and alive():
        if answers(url):
            return True
        time.sleep(0.25)
    return False


class StaticServer:
    """Anka's own file server for one folder, on 127.0.0.1; it shows a program in /programs.

    It serves GET and HEAD of files only: no folder listing, no hidden file, no file the user keeps
    private, no file reached through a link out of the folder, and only to a Host of this computer.
    """

    def __init__(self, number: int, root: Path, port: int) -> None:
        self.number = number
        self.command = f"Anka's file server for {root.name or 'this folder'} (port {port})"
        self.root = root
        self.started = time.monotonic()
        self.port = port
        self.url = f"http://127.0.0.1:{port}"
        self._private = patterns_for(root)
        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", port), _Handler)
        self._server.owner = self
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        self._running = True

    def allowed_host(self, host: str) -> bool:
        """Only this computer's own names, with this server's port (a page of another name is refused)."""
        return host.lower() in {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}

    def file_for(self, path: str) -> Optional[Path]:
        """The file a decoded address names, when it is one that may be served; else None."""
        if any(mark in path for mark in ("\\", ":", "\x00")):
            return None  # Windows drives and streams, and no other kind of name.
        parts = [part for part in path.split("/") if part not in ("", ".")]
        if any(part == ".." or part.startswith(".") for part in parts):
            return None
        relative = "/".join(parts)
        if relative and is_private(relative, self._private):
            return None
        target = self.root.joinpath(*parts)
        if target.is_dir() or path.endswith("/") or not parts:
            target = target / "index.html"
        try:
            resolved = target.resolve()
            resolved.relative_to(self.root.resolve())
        except (OSError, ValueError):
            return None  # A link out of the folder is not followed.
        return resolved if resolved.is_file() else None

    @property
    def running(self) -> bool:
        return self._running

    @property
    def restarting(self) -> bool:
        return False

    @property
    def state(self) -> str:
        return "running" if self._running else "stopped"

    def news(self) -> str:
        return ""

    def printed(self) -> str:
        return ""

    def watch_lines(self) -> List[str]:
        return []

    def has_news(self) -> bool:
        return False

    async def stop(self) -> None:
        self.kill()

    def kill(self) -> None:
        if self._running:
            self._running = False
            self._server.shutdown()
            self._server.server_close()


class _Handler(http.server.BaseHTTPRequestHandler):
    """Reads and sends one file of the owner's folder; everything else is an error."""

    server_version = "AnkaFiles"
    sys_version = ""

    def do_GET(self) -> None:
        self._send(body=True)

    def do_HEAD(self) -> None:
        self._send(body=False)

    def _send(self, body: bool) -> None:
        owner = self.server.owner
        if not owner.allowed_host(self.headers.get("Host", "")):
            self.send_error(403)
            return
        target = owner.file_for(unquote(urlsplit(self.path).path))
        if target is None:
            self.send_error(404)
            return
        data = target.read_bytes()
        self.send_response(200)
        self.send_header(
            "Content-Type", mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        )
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if body:
            self.wfile.write(data)

    def log_message(self, *args: Any) -> None:  # Nothing is printed to the console.
        return
