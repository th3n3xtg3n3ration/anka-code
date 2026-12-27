# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Which conversations are open right now, in every console and window of this user.

Each running process writes one small file in Anka's own sessions folder: its process number,
the conversation it has open, when it began, and what it is doing now. The files are written
whole (atomically), and only the owner can read them where the system has modes. A file whose
process has ended is left out and removed. There is no network and no port, so nothing here
can reach another computer.

Reading this is information only: a listed conversation gives no right to anything, and what
another conversation is doing is data.
"""

from __future__ import annotations

import atexit
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from anka.conversation import chats
from anka.conversation.session import ConversationSession, SessionManager, _write_text
from anka.execution.process import pid_alive

FOLDER = "presence"
MAX_DOING = 80  # Characters of what a conversation is doing, as one line.
_registered: set = set()  # Folders whose own file is removed at exit, once per process.


@dataclass(frozen=True)
class Open:
    """One open conversation, as the other consoles and the window list it."""

    pid: int
    session_id: str
    label: str  # Its title, or its first request, cut to one line.
    project: str  # The folder of the project it belongs to.
    doing: str  # What it works on now; empty when it is free.
    since: float  # When this process took the conversation up (seconds since 1970).
    own: bool  # Whether this is the console or window that asks.

    @property
    def busy(self) -> bool:
        return bool(self.doing)


def _folder(manager: SessionManager) -> Path:
    """Made only by announce: looking, or ending a private conversation, leaves nothing behind."""
    return manager.storage_dir / FOLDER


def _own_path(manager: SessionManager) -> Path:
    return _folder(manager) / f"{os.getpid()}.json"


def _clean(text: str) -> str:
    return " ".join(str(text).split())[:MAX_DOING]


def announce(manager: SessionManager, session_id: str, doing: str = "") -> None:
    """Say that this process has this conversation open, and what it is doing (empty when free).

    The file is rewritten whole, so a reader never sees half of it. A full disk must not stop
    the work, so write errors are ignored here, as the open mark ignores them.
    """
    manager._validate_session_id(session_id)
    path = _own_path(manager)
    since = time.time()
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(old, dict) and old.get("session") == session_id:
            since = float(old.get("since", since))  # The same conversation goes on, not a new one.
    except (OSError, ValueError, TypeError):
        pass
    record = {
        "pid": os.getpid(),
        "session": session_id,
        "since": since,
        "doing": _clean(doing),
    }
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        _write_text(path, json.dumps(record, ensure_ascii=False))
    except OSError:
        return
    key = str(path.parent)
    if key not in _registered:
        _registered.add(key)
        atexit.register(retire, manager)


def retire(manager: SessionManager) -> None:
    """This process has no conversation open any more: its file goes.

    Nothing is created here: a conversation that was private, or never announced, leaves no folder.
    """
    try:
        (manager.storage_dir / FOLDER / f"{os.getpid()}.json").unlink(missing_ok=True)
    except OSError:
        pass


def _read(path: Path) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("pid"), int):
        return None
    if not isinstance(data.get("session"), str):
        return None
    return data


def live(manager: SessionManager) -> List[Open]:
    """The conversations open in running processes, this process included; ended ones are removed.

    The newest first. A conversation is listed once even if two processes claim it: the one
    started last is kept, because the other is about to be closed by the system anyway.
    """
    found: Dict[str, Open] = {}
    folder = _folder(manager)
    for path in folder.glob("*.json"):
        data = _read(path)
        if data is None:
            continue
        pid = data["pid"]
        if pid != os.getpid() and not pid_alive(pid):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            continue
        session_id = data["session"]
        try:
            manager._validate_session_id(session_id)
        except (KeyError, ValueError):
            continue
        label, project = _label(manager, session_id)
        opened = Open(
            pid=pid,
            session_id=session_id,
            label=label,
            project=project,
            doing=_clean(str(data.get("doing", ""))),
            since=float(data.get("since", 0) or 0),
            own=pid == os.getpid(),
        )
        kept = found.get(session_id)
        if kept is None or opened.since > kept.since:
            found[session_id] = opened
    return sorted(found.values(), key=lambda item: item.since, reverse=True)


def _label(manager: SessionManager, session_id: str) -> "tuple[str, str]":
    """The title (or first request) and the project folder of a stored conversation."""
    try:
        with chats._keeping_active(manager):
            session: ConversationSession = manager.resume(session_id)
    except (KeyError, ValueError, OSError):
        return session_id, ""
    label = session.title or (session.turns[0].user_prompt if session.turns else "")
    return _clean(label) or session_id, session.workspace or ""


def minutes_open(item: Open, now: Optional[float] = None) -> int:
    return max(0, int(((now if now is not None else time.time()) - item.since) // 60))


def match(items: List[Open], name: str) -> List[Open]:
    """The open conversations a name means: a number as /live lists it, or words of the title or project."""
    name = " ".join(name.split()).casefold()
    if name.isdigit():
        number = int(name)
        return [items[number - 1]] if 1 <= number <= len(items) else []
    found = []
    for item in items:
        project = os.path.basename(item.project.rstrip("/\\")).casefold()
        if name in (item.label.casefold(), project) or (name and name in item.label.casefold()):
            found.append(item)
    return found
