# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The steps of a browser conversation, kept with it so that they can be watched again.

Each step of browse and of use_page is written down: the step, the address without its query,
and a small picture when the page allows one. A page with a password field gets no picture at
all. The store holds at most 200 steps and 50 MB; the oldest go first. It lives in a folder
next to the conversation and goes with it when the conversation is deleted.
"""

from __future__ import annotations

import json
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import urlsplit, urlunsplit

from anka.agent.hidden import hide, known_values
from anka.workspace import atomic_write

MAX_STEPS = 200
MAX_BYTES = 50 * 1024 * 1024
MAX_NOTE = 300
INDEX = "steps.json"
# A pause the window has not refreshed for this long counts as going on: the window was closed.
STALE_SECONDS = 30.0
# A path part this long and this plain is a token, such as the one in /reset/TOKEN: it is cut.
TOKEN = re.compile(r"[A-Za-z0-9_\-]{20,}")


def address_of(url: str) -> str:
    """The address without user name, query and fragment: a query may hold a token or a search."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if not parts.scheme or not parts.netloc:
        return ""
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    path = "/".join("…" if TOKEN.fullmatch(part) else part for part in parts.path.split("/"))
    return urlunsplit((parts.scheme, host + port, path, "", ""))


EVENT_KEYS = ("kind", "x", "y", "width", "height", "name", "text", "at", "from_x", "from_y")


def pointer_event(event: Dict[str, Any]) -> Dict[str, Any]:
    """Keep only the known keys, short texts and numbers; anything else is not stored."""
    kept: Dict[str, Any] = {}
    for key in EVENT_KEYS:
        value = event.get(key)
        if key in {"x", "y", "width", "height", "at", "from_x", "from_y"}:
            kept[key] = float(value) if isinstance(value, (int, float)) else 0.0
        else:
            kept[key] = str(value or "")[:200]
    return kept


def has_password(items: Sequence[Dict[str, Any]]) -> bool:
    """True when the page has a password field: such a page gets no picture."""
    return any(bool(item.get("password")) for item in items if isinstance(item, dict))


class StepRecorder:
    """The steps of one conversation's browser, in order, with their pictures."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._lock = threading.Lock()

    def _load(self) -> List[Dict[str, Any]]:
        try:
            data = json.loads((self.folder / INDEX).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        steps = data.get("steps") if isinstance(data, dict) else None
        return [s for s in steps if isinstance(s, dict)] if isinstance(steps, list) else []

    def _save(self, steps: List[Dict[str, Any]]) -> None:
        body = json.dumps({"steps": steps}, ensure_ascii=False, indent=1).encode("utf-8")
        atomic_write(self.folder / INDEX, body)

    def steps(self) -> List[Dict[str, Any]]:
        with self._lock:
            return self._load()

    def picture(self, number: int) -> Optional[bytes]:
        """The picture of the step with this number, or None; the file name is ours, never the page's."""
        with self._lock:
            for step in self._load():
                if step.get("n") == number and step.get("picture"):
                    try:
                        return (self.folder / str(step["picture"])).read_bytes()
                    except OSError:
                        return None
        return None

    def add(
        self,
        action: str,
        url: str,
        note: str,
        picture: Optional[bytes] = None,
        event: Optional[Dict[str, Any]] = None,
        view: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Write one step. A picture is kept only when the caller gives one.

        ``event`` is where the pointer of Anka was: kind, x, y, width, height, name, text, at.
        The viewer draws it over the picture; it is never put into the page.
        """
        with self._lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            steps = self._load()
            number = max([int(s.get("n", 0)) for s in steps] + [0]) + 1
            name = f"{number:06d}.png" if picture else ""
            if picture:
                atomic_write(self.folder / name, picture)
            secrets = known_values()
            step = {
                "n": number,
                "time": int(time.time()),
                "action": action[:20],
                "address": address_of(url)[:500],
                "note": hide(" ".join(note.split()), secrets)[:MAX_NOTE],
                "picture": name,
                "bytes": len(picture or b""),
            }
            if view:
                # The page's size in its own pixels: the pointer is placed in percent of it.
                step["view"] = {
                    "width": float(view.get("width") or 0),
                    "height": float(view.get("height") or 0),
                }
            if event:
                step["event"] = pointer_event(event)
                for key in ("name", "text"):
                    step["event"][key] = hide(step["event"][key], secrets)
            steps.append(step)
            steps = self._trim(steps)
            self._save(steps)
            return step

    def _trim(self, steps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Drop the oldest steps, with their pictures, until the caps hold; the newest always stays."""
        total = sum(int(s.get("bytes", 0)) for s in steps)
        while len(steps) > 1 and (len(steps) > MAX_STEPS or total > MAX_BYTES):
            old = steps.pop(0)
            total -= int(old.get("bytes", 0))
            if old.get("picture"):
                (self.folder / str(old["picture"])).unlink(missing_ok=True)
        return steps

    def delete(self) -> None:
        """The conversation is deleted: its steps and pictures go with it."""
        with self._lock:
            shutil.rmtree(self.folder, ignore_errors=True)


PAUSE = "paused"
# The window has taken the page over (see takeover.py); it is refreshed like the pause.
TAKEN = "taken"
# The address a paused page was at, kept only while its step waits, for the window to reopen.
WHERE = "where"


def fresh(flag: Path, now: Optional[float] = None) -> bool:
    """Whether a flag the window writes is there and still refreshed; a flag that is not is gone."""
    try:
        body = json.loads(flag.read_text(encoding="utf-8"))
        at = float(body["at"])
    except (OSError, ValueError, TypeError, KeyError):
        return False
    return (time.time() if now is None else now) - at <= STALE_SECONDS


def paused(folder: Path, now: Optional[float] = None) -> bool:
    """Whether the window has paused this conversation's browser and still refreshes it.

    A flag the window has not refreshed for 30 seconds, or one that cannot be read, counts as
    going on: a window that was closed or killed must not leave the browser waiting for ever.
    """
    return fresh(folder / PAUSE, now)


def set_paused(folder: Path, on: bool, by: str = "window", now: Optional[float] = None) -> None:
    """Pause or go on. The flag says who set it and when, so that the console can tell the window."""
    if on:
        folder.mkdir(parents=True, exist_ok=True)
        stamp = time.time() if now is None else now
        atomic_write(folder / PAUSE, json.dumps({"by": by, "at": stamp}).encode("utf-8"))
    else:
        (folder / PAUSE).unlink(missing_ok=True)


class Gate:
    """Pause and go on for the browser: a paused step waits before it starts."""

    def __init__(self, folder: Optional[Path] = None) -> None:
        # The conversation's folder; the window writes its pause flag there.
        self.folder = folder
        self._go = threading.Event()
        self._go.set()
        self._tick = threading.Event()  # Never set: the wait below only looks again later.
        # True while a step waits here; the console shows its line then.
        self.waiting = False
        # Set when the user had the page in the window while the step waited: it is looked at anew.
        self.was_taken = False

    @property
    def paused(self) -> bool:
        if not self._go.is_set():
            return True
        return self.folder is not None and (paused(self.folder) or self.has_user())

    def has_user(self) -> bool:
        """The user has the page in the window: Anka reads nothing of it until it is given back."""
        return self.folder is not None and fresh(self.folder / TAKEN)

    def pause(self) -> None:
        self._go.clear()

    def go_on(self) -> None:
        self._go.set()
        if self.folder is not None:
            set_paused(self.folder, False)

    def wait(self, stop: Optional[threading.Event] = None) -> None:
        """Return when going on, or when the work is stopped; never waits without looking at stop."""
        self.waiting = True
        try:
            while self.paused:
                if self.has_user():
                    self.was_taken = True
                if stop is not None and stop.is_set():
                    return
                self._tick.wait(0.2)
        finally:
            self.waiting = False


# Words that say "go on" to a paused browser, in the languages Anka speaks.
GO_WORDS = {"go on", "continue", "resume", "devam", "devam et", "sürdür"}


def is_go_word(text: str) -> bool:
    return " ".join(text.split()).rstrip(".!?").lower() in GO_WORDS
