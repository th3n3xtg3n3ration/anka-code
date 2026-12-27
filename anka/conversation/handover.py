# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""One conversation carried on in a chat app: the owner's words there, the answers back there.

The owner says yes once in the console ("go on with this conversation in Telegram"); the yes names
what leaves this computer. While it is on, the owner's own private messages to the bot become the
conversation's words: when the conversation is open here and idle the console runs them as the
owner's typed words, otherwise they wait in its inbox. Each answer goes back to the chat, shortened.
It ends with "stop here" in the chat, with "stop" in the console, or when the console closes.

Messages are files, one per message, in the Anka folder (0700/0600): nothing is sent by this module;
the bot of the chat app reads the outbox and sends. A chat message never gives a right: it is never
a yes, never a change of mode, rules or folders, and the chat app only proves the owner by its own
owner check.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional

from anka.agent import hidden
from anka.conversation import inbox
from anka.conversation.session import SessionManager, _write_text
from anka.execution.process import pid_alive

FOLDER = "handover"
MAX_BACK = 1200  # Characters of one answer sent back to the chat.
MAX_WORDS = 800  # Characters of one owner message taken from the chat.
APPS = ("telegram",)


class HandoverError(ValueError):
    """Refused, with the reason in plain words."""


def _folder(manager: SessionManager, *parts: str) -> Path:
    path = manager.storage_dir / FOLDER
    for part in parts:
        path = path / part
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def _app(app: str) -> str:
    if app not in APPS:
        raise HandoverError("That chat app is not known here")
    return app


def start(
    manager: SessionManager, session: str, app: str, chat_id: int, now: Optional[float] = None
) -> Dict[str, Any]:
    """Carry this conversation on in the chat; the console has the owner's yes before this."""
    return _start(manager, session, app, chat_id, now)


def _start(
    manager: SessionManager, session: str, app: str, chat_id: int, now: Optional[float]
) -> Dict[str, Any]:
    """Carry this conversation on in the chat; the console has the owner's yes before this."""
    app = _app(app)
    manager._validate_session_id(session)
    record = {
        "session": session,
        "app": app,
        "chat_id": int(chat_id),
        "since": time.time() if now is None else now,
        "pid": os.getpid(),  # The console that carries it; a record of a console that is gone is asked about.
    }
    _write_text(_folder(manager) / f"{app}.json", json.dumps(record))
    return record


def current(manager: SessionManager, app: str) -> Optional[Dict[str, Any]]:
    """The conversation carried on in this chat app, if any; a damaged file is no handover."""
    app = _app(app)
    path = manager.storage_dir / FOLDER / f"{app}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("app") != app:
        return None
    return data


def end(manager: SessionManager, app: str) -> bool:
    """Stop carrying the conversation on in the chat; returns whether one was on."""
    record = current(manager, app)
    path = manager.storage_dir / FOLDER / f"{_app(app)}.json"
    if path.is_file():
        path.unlink()
    return record is not None


def chat_in(
    manager: SessionManager, app: str, text: str, now: Optional[float] = None
) -> Dict[str, Any]:
    """The owner's words from the chat, for the carried conversation: waiting in its inbox."""
    record = current(manager, app)
    if record is None:
        raise HandoverError("No conversation is carried on in this chat")
    body = " ".join(str(text).split())[:MAX_WORDS]
    if not body:
        raise HandoverError("The message is empty")
    return inbox.owner_words(manager, record["session"], body, now)


def send_back(manager: SessionManager, app: str, text: str) -> bool:
    """An answer of the carried conversation, shortened and with secrets hidden, kept in the chat
    outbox (anka/cli/chat_outbox.py), which the bot of the chat app sends from, once and in order."""
    record = current(manager, app)
    if record is None:
        return False
    body = " ".join(str(text).split())
    if not body:
        return False
    # Hidden before it is cut: half a key at the cut would no longer be known as one.
    body = hidden.hide(body, hidden.known_values())
    if len(body) > MAX_BACK:
        body = body[: MAX_BACK - 1].rstrip() + "…"
    from anka.cli.chat_outbox import Outbox

    Outbox().keep(_app(app), str(record["chat_id"]), body, kind="reply")
    return True


def ended_by_console(record: Dict[str, Any]) -> bool:
    """A record of a console that is no longer running: it is never picked up silently."""
    pid = record.get("pid")
    return isinstance(pid, int) and not pid_alive(pid)
