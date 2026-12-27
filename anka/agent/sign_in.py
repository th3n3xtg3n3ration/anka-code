# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Signed-in sessions of other sites: the user signs in by himself, Anka keeps only the cookies.

The user signs in in a visible window of Anka's own browser, which starts with a new empty
profile. When the user says so, the cookies of that site are kept, one file per site, in a folder
only the user can read. No password, no page and no other cookie is kept, and the browser's
profile is thrown away with the window. The model never gets a cookie: they go from the file
straight to the browser, and a page is opened with them only for the very site that was signed in.
Cookies are kept encrypted when the ``cryptography`` package and the system key store are both
there; otherwise the file is only readable by the user (see docs/limits.md).
"""

from __future__ import annotations

import atexit
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlsplit

from anka.agent.devtools import Closed, DevTools, DevToolsError, page_socket
from anka.cli.language import t
from anka.execution.netproxy import NetProxy
from anka.execution.process import NEW_GROUP, end_group, watch_group
from anka.workspace import SIGN_IN_FOLDER, atomic_write, config_root

SUBDIR = SIGN_IN_FOLDER
KEY_SERVICE = "anka-sessions"
KEY_NAME = "session-key"
# Names of hosts only: no dots at the ends, no slashes, no addresses that are not names.
HOST = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)
KEEP = ("name", "value", "domain", "path", "expires", "httpOnly", "secure", "sameSite")
# How long the sign-in window may stay open before it is closed by itself.
WINDOW_LIMIT = 900.0
START_LIMIT = 30.0


class SignInError(RuntimeError):
    """A sign-in or a stored session that cannot be used; the text is for the user."""


def root() -> Path:
    """The folder of the sessions: private to the user, created on first use."""
    path = config_root() / SUBDIR
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass  # Windows has no such modes; its folder is the user's own.
    return path


def host_of(url: str) -> str:
    """The host of a secure address of the internet, or an empty text when it is not one."""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not HOST.fullmatch(host):
        return ""
    # An address of numbers is not a site's name; this computer's and test names are not the internet's.
    if host.rsplit(".", 1)[-1].isdigit() or host.endswith((".localhost", ".test", ".invalid")):
        return ""
    return host


def _file(host: str) -> Path:
    if not HOST.fullmatch(host):
        raise SignInError(t("That is not the name of a site."))
    return root() / f"{host}.json"


def _matches(domain: str, host: str) -> bool:
    """Whether a cookie of this domain may go to this host: the same name or a parent of it."""
    name = domain.lstrip(".").lower()
    return bool(name) and (host == name or host.endswith("." + name))


def keep(cookies: Iterable[Dict[str, Any]], host: str) -> List[Dict[str, Any]]:
    """Only the cookies this site set itself, and only the fields a browser needs to send them."""
    kept = []
    for cookie in cookies:
        if not isinstance(cookie, dict) or not _matches(str(cookie.get("domain", "")), host):
            continue
        kept.append({key: cookie[key] for key in KEEP if key in cookie})
    return kept


def save(host: str, cookies: Iterable[Dict[str, Any]]) -> int:
    """Keep the session of this site, replacing an older one; returns how many cookies were kept."""
    kept = keep(cookies, host)
    if not kept:
        raise SignInError(t("No sign-in was found for that site. Sign in first."))
    body = json.dumps({"host": host, "cookies": kept}, ensure_ascii=False).encode("utf-8")
    atomic_write(_file(host), _seal(body))
    return len(kept)


def load(host: str) -> List[Dict[str, Any]]:
    """The cookies kept for this site, or none when there are none or the file cannot be read."""
    path = _file(host)
    if not path.is_file():
        return []
    try:
        data = json.loads(_open(path.read_bytes()).decode("utf-8"))
    except (OSError, ValueError, SignInError):
        return []  # A damaged file is no session; the user signs in again.
    if not isinstance(data, dict) or data.get("host") != host:
        return []
    return keep(data.get("cookies") or [], host)


def forget(host: str) -> bool:
    """Delete the session kept for this site; True when one was there."""
    path = _file(host)
    if not path.is_file():
        return False
    path.unlink()
    return True


def names() -> List[str]:
    """The sites that have a kept session, by name."""
    try:
        found = sorted(p.stem for p in root().glob("*.json") if HOST.fullmatch(p.stem))
    except OSError:
        return []
    return found


def cookies_for(url: str) -> List[Dict[str, Any]]:
    """The cookies to send with a page of this address: only for the site that was signed in."""
    host = host_of(url)
    return load(host) if host else []


# Encryption: with the cryptography package and a key in the system key store, the file holds a
# sealed token; otherwise it is plain JSON in a file only the user can read.
_MARK = b"ANKA-SEALED1\n"


def _key() -> Optional[bytes]:
    try:
        import keyring  # the system key store; the package is a dependency of Anka
    except ImportError:
        return None
    try:
        found = keyring.get_password(KEY_SERVICE, KEY_NAME)
        if not found:
            from cryptography.fernet import Fernet  # type: ignore[import-not-found]

            found = Fernet.generate_key().decode("ascii")
            keyring.set_password(KEY_SERVICE, KEY_NAME, found)
        return found.encode("ascii")
    except Exception:  # noqa: BLE001 - no key store here: plain, but private, is the fallback
        return None


def _seal(body: bytes) -> bytes:
    key = _key() if _has_crypto() else None
    if not key:
        return body
    from cryptography.fernet import Fernet  # type: ignore[import-not-found]

    return _MARK + Fernet(key).encrypt(body)


def _open(raw: bytes) -> bytes:
    if not raw.startswith(_MARK):
        return raw
    key = _key() if _has_crypto() else None
    if not key:
        raise SignInError(t("The session is sealed, and no key is here to open it."))
    from cryptography.fernet import Fernet, InvalidToken  # type: ignore[import-not-found]

    try:
        return Fernet(key).decrypt(raw[len(_MARK) :])
    except InvalidToken as error:
        raise SignInError(t("The session cannot be opened.")) from error


def sealed() -> bool:
    """Whether kept sessions are sealed here; without it the cookies are plain, and the user is told."""
    return _has_crypto() and bool(_key())


def _has_crypto() -> bool:
    try:
        import cryptography.fernet  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        return False
    return True


class Window:
    """A visible browser of Anka's own, with a new profile, and its connection to the user's page."""

    def __init__(self, client: DevTools, proc: subprocess.Popen, guards: "_Guards") -> None:
        self.client = client
        self.proc = proc
        self.guards = guards
        self.opened = time.monotonic()

    def cookies(self) -> List[Dict[str, Any]]:
        """All cookies of this window's browser; they are filtered by the caller."""
        reply = self.client.call("Network.getAllCookies")
        return list(reply.get("cookies") or [])

    def close(self) -> None:
        try:
            self.client.close()
        finally:
            # The guards stop the browser group, the proxy and remove the profile, in reverse order.
            self.guards.close()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass


def open_window(
    browser: str, url: str, stop: Optional[threading.Event] = None, headless: bool = False
) -> Window:
    """Show a window of Anka's browser at a secure address of the internet, for the user to sign in."""
    host = host_of(url)
    if not host:
        raise SignInError(t("The sign-in needs a secure address (https://) of a site."))
    stop = stop or threading.Event()
    deadline = time.monotonic() + START_LIMIT
    profile = tempfile.mkdtemp(prefix="anka-sign-in-")
    guards = _Guards()
    # Undone last: the profile goes only after the browser has been stopped.
    guards.callback(lambda: shutil.rmtree(profile, ignore_errors=True))
    # The window goes through the same proxy as the browsing: only public names, port 443.
    proxy = NetProxy(None, ports=(443,), require_auth=False)
    proxy.start()
    guards.callback(proxy.stop)
    log = os.path.join(profile, "stderr.log")
    try:
        with open(log, "w", encoding="utf-8") as stderr:
            proc = subprocess.Popen(
                [
                    browser,
                    "--remote-debugging-port=0",
                    f"--user-data-dir={os.path.join(profile, 'profile')}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-extensions",
                    "--disable-sync",
                    "--disable-default-apps",
                    *(["--headless=new"] if headless else []),
                    f"--proxy-server=http://127.0.0.1:{proxy.port}",
                    "--proxy-bypass-list=<-loopback>",
                    "--disable-quic",
                    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                    url,
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=stderr,
                **NEW_GROUP,
            )
        watch_group(proc.pid)
        guards.callback(lambda: end_group(proc.pid))
        port = _port(log, deadline, stop)
        address = page_socket(port, deadline) if port else None
        if address is None:
            raise SignInError(t("The browser did not open a window."))
        client = DevTools(address, deadline + WINDOW_LIMIT, stop, lambda name, data: None)
        return Window(client, proc, guards)
    except BaseException:
        guards.close()
        raise


class _Guards:
    """Things to undo when the window ends, in the reverse order they were made."""

    def __init__(self) -> None:
        self.items: List[Any] = []

    def callback(self, action: Any) -> None:
        self.items.append(action)

    def close(self) -> None:
        while self.items:
            self.items.pop()()


def _port(log: str, deadline: float, stop: threading.Event) -> Optional[int]:
    marker = "DevTools listening on ws://127.0.0.1:"
    while time.monotonic() < deadline and not stop.is_set():
        try:
            with open(log, encoding="utf-8", errors="replace") as text:
                for line in text:
                    if marker in line:
                        return int(line.split(marker, 1)[1].split("/", 1)[0])
        except OSError:
            pass
        time.sleep(0.05)  # The browser is still starting.
    return None


# Windows that the user is signing in in, by site; one at a time for each site.
_open_windows: Dict[str, Window] = {}
_lock = threading.Lock()


def begin(browser: str, url: str, headless: bool = False) -> str:
    """Open the sign-in window for a site; the user says when they are done. Returns the site."""
    host = host_of(url)
    with _lock:
        old = _open_windows.pop(host, None)
    if old is not None:
        old.close()
    window = open_window(browser, url, headless=headless)
    with _lock:
        _open_windows[host] = window
    return host


def finish(host: str) -> int:
    """Keep the session of the window the user signed in in, then close that window."""
    with _lock:
        window = _open_windows.pop(host, None)
    if window is None:
        raise SignInError(t("No sign-in window is open for {host}. Sign in first.", host=host))
    try:
        return save(host, window.cookies())
    except DevToolsError as error:
        raise SignInError(t("The sign-in window could not give its cookies.")) from error
    finally:
        window.close()


def end_all() -> None:
    """Close the sign-in windows that are still open, when the console ends."""
    with _lock:
        windows = list(_open_windows.values())
        _open_windows.clear()
    for window in windows:
        try:
            window.close()
        except (OSError, Closed):
            pass


atexit.register(end_all)
