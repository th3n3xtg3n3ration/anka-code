# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Taking over a paused page: Anka's browser opens it in a window the user can see.

The window has a profile of its own under the config folder, never the user's own browser profile.
What the user types there is not read by Anka: when the window is given back, Anka goes to the
address the step was at and looks at the page again before its next act.
"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from anka.agent import sign_in
from anka.agent.browse_record import TAKEN, WHERE, fresh
from anka.execution.process import NEW_GROUP, end_group
from anka.workspace import atomic_write, config_root

# The windows Anka opened, by conversation folder, so that giving back can end them.
OPEN: Dict[str, subprocess.Popen] = {}
# A secure site's window is opened through sign_in: its own new profile, and its cookies can be read back.
WINDOWS: Dict[str, Tuple[sign_in.Window, str]] = {}
# What the user signed in with, kept in the conversation's own folder, for that site only.
SIGN_IN = "takeover-sign-in.json"


def profile_dir() -> Path:
    """Anka's own profile for the windows it opens; never the user's browser profile."""
    return config_root() / "takeover-profile"


def arguments(browser: str, url: str, profile: Path) -> List[str]:
    """The command of a visible window: no headless mode, no remote debugging, no proxy of ours."""
    return [
        browser,
        f"--user-data-dir={profile}",
        "--window-size=1200,800",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--new-window",
        url,
    ]


def reachable(url: str) -> bool:
    """Only a web address is opened; a file or any other scheme is not something to hand over."""
    return urlsplit(url).scheme in ("http", "https") and bool(urlsplit(url).hostname)


def launch(command: List[str]) -> subprocess.Popen:
    """Start the window; its own process group, so giving back can end all of it."""
    return subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **NEW_GROUP,
    )


def taken(folder: Optional[Path], now: Optional[float] = None) -> bool:
    """Whether the user has the page; a flag the window stopped refreshing counts as given back."""
    return folder is not None and fresh(folder / TAKEN, now)


def set_taken(folder: Path, on: bool, by: str = "window", now: Optional[float] = None) -> None:
    if on:
        stamp = time.time() if now is None else now
        folder.mkdir(parents=True, exist_ok=True)
        atomic_write(folder / TAKEN, json.dumps({"by": by, "at": stamp}).encode("utf-8"))
    else:
        (folder / TAKEN).unlink(missing_ok=True)


def start(
    browser: str,
    url: str,
    folder: Path,
    open_window: Optional[Callable[[List[str]], subprocess.Popen]] = None,
) -> Optional[subprocess.Popen]:
    """Open the page in a visible window and mark the page as the user's."""
    if not reachable(url):
        raise ValueError("only a web address can be taken over")
    host = sign_in.host_of(url)
    if host and open_window is None:
        window = sign_in.open_window(browser, url)
        WINDOWS[str(folder)] = (window, host)
        set_taken(folder, True)
        return None
    profile = profile_dir()
    profile.mkdir(parents=True, exist_ok=True)
    proc = (open_window or launch)(arguments(browser, url, profile))
    OPEN[str(folder)] = proc
    set_taken(folder, True)
    return proc


def give_back(folder: Path) -> Optional[Dict[str, Any]]:
    """The window goes away and the page is Anka's again.

    What the user signed in with on a secure site is kept for this conversation only, in its folder,
    and only for that site; the answer names the site and how many cookies were kept, for the screen.
    """
    set_taken(folder, False)
    proc = OPEN.pop(str(folder), None)
    if proc is not None and proc.poll() is None:
        end_group(proc.pid)
    entry = WINDOWS.pop(str(folder), None)
    if entry is None:
        return None
    window, host = entry
    try:
        kept = sign_in.keep(window.cookies(), host)
    except Exception:  # noqa: BLE001 - a window that cannot give its cookies keeps none
        kept = []
    finally:
        window.close()
    if not kept:
        return None
    body = json.dumps({"host": host, "cookies": kept}, ensure_ascii=False).encode("utf-8")
    atomic_write(folder / SIGN_IN, sign_in._seal(body))
    return {"host": host, "cookies": len(kept)}


def given_cookies(folder: Optional[Path], url: str) -> List[Dict[str, Any]]:
    """The sign-in the user gave this conversation, for this site only; none for any other address."""
    host = sign_in.host_of(url)
    if folder is None or not host:
        return []
    try:
        data = json.loads(sign_in._open((folder / SIGN_IN).read_bytes()).decode("utf-8"))
    except (OSError, ValueError, sign_in.SignInError):
        return []
    if not isinstance(data, dict) or data.get("host") != host:
        return []
    return sign_in.keep(data.get("cookies") or [], host)


def set_where(folder: Path, url: Optional[str]) -> None:
    if url:
        atomic_write(folder / WHERE, url.encode("utf-8"))
    else:
        (folder / WHERE).unlink(missing_ok=True)


def read_where(folder: Path) -> Optional[str]:
    try:
        return (folder / WHERE).read_text(encoding="utf-8").strip() or None
    except OSError:
        return None
