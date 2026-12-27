# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The outbox: what Anka wants to say in a chat app is kept on disk before it is sent.

Each message goes: kept, marked as being sent, sent, removed. A crash or a lost connection leaves the
message in the file, and the next start sends it once more, in order. A message that may have
reached the app before the crash is sent with "(sent again)" first, so a double is never silent.
An approval question is never sent again: a question left over is dropped, and the question is
asked anew (see chat_approvals). The file holds at most 50 messages, none older than a day, and it
is written 0600 (atomic_write), in the config folder, never in a project.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from anka.cli.language import t
from anka.execution.filelock import exclusive
from anka.workspace import atomic_write, config_root

MAX_ITEMS = 50
MAX_AGE_SECONDS = 24 * 3600
KINDS = ("reply", "news", "question")
DAMAGED = (
    "outbox.damaged.json"  # A file that cannot be read is moved here once, never written over.
)
REFUSED, NOT_SENT, MAYBE = "refused", "not_sent", "maybe"
LOG = logging.getLogger("anka.cli.chat_outbox")


class Refused(Exception):
    """The app refused this message for good (a 4xx other than 408 and 429): it is dropped."""


class NotSent(Exception):
    """The message did not leave this computer (the connection was refused): it is not marked again."""


def verdict(exc: BaseException) -> str:
    """REFUSED: the app will not take this message, ever. NOT_SENT: nothing left this computer.
    MAYBE: the message may have arrived (a lost answer, a timeout, a process that died)."""
    if isinstance(exc, Refused):
        return REFUSED
    status = int(getattr(exc, "status", 0) or 0)
    if 400 <= status < 500 and status not in (408, 429):
        return REFUSED
    if isinstance(exc, NotSent) or getattr(exc, "not_sent", False):
        return NOT_SENT
    return MAYBE


def never_connected(exc: BaseException) -> bool:
    """True when the connection was refused or the name did not resolve: nothing was sent."""
    seen: Any = exc
    for _ in range(6):  # urllib wraps the socket error in a reason; a few levels are enough.
        if isinstance(seen, (ConnectionRefusedError, socket.gaierror)):
            return True
        seen = getattr(seen, "reason", None) or seen.__cause__ or seen.__context__
        if seen is None:
            break
    return False


def outbox_path() -> Path:
    return config_root() / "chat" / "outbox.json"


class Outbox:
    def __init__(
        self,
        path: Optional[Path] = None,
        clock: Callable[[], float] = time.time,
        dropped: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        self.path = path or outbox_path()
        self._clock = clock
        self._dropped_hook = dropped  # Told of each question dropped: its offer is forgotten.
        self._flushing = threading.Lock()  # One sender at a time: two would send a message twice.

    def _read(self) -> List[Dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, ValueError):
            self._set_aside()  # Damaged: moved aside once, so that nothing is written over it.
            return []
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list):
            self._set_aside()
            return []
        now = self._clock()
        kept = [
            i
            for i in items
            if isinstance(i, dict)
            and isinstance(i.get("text"), str)
            and i.get("kind") in KINDS
            and now - float(i.get("created", 0)) < MAX_AGE_SECONDS
        ]
        return kept

    def _set_aside(self) -> None:
        target = self.path.with_name(DAMAGED)
        try:
            os.replace(self.path, target)
            if os.name != "nt":
                os.chmod(target, 0o600)
        except OSError:
            pass  # Nothing is sent from it either way.

    def _write(self, items: List[Dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        atomic_write(self.path, json.dumps({"items": items}, ensure_ascii=False).encode("utf-8"))

    def keep(
        self,
        app: str,
        conversation: str,
        text: str,
        thread: str = "",
        kind: str = "reply",
        ref: Optional[Dict[str, str]] = None,
    ) -> str:
        """Keeps one message before it is sent; returns its id. The oldest go when there are 50."""
        if kind not in KINDS:
            raise ValueError(kind)
        item = {
            "id": uuid.uuid4().hex,
            "app": app,
            "conversation": conversation,
            "thread": thread,
            "text": text[:3000],
            "kind": kind,
            "ref": {str(k): str(v) for k, v in (ref or {}).items()},
            "sending": False,
            "created": self._clock(),
        }
        with exclusive(self.path.with_suffix(".lock")):
            items = self._read()
            items.append(item)
            self._write(items[-MAX_ITEMS:])
        return item["id"]

    def _set_sending(self, item_id: str, value: bool) -> None:
        """Written before a send (True) and after a refused connection (False)."""
        with exclusive(self.path.with_suffix(".lock")):
            items = self._read()
            for item in items:
                if item["id"] == item_id:
                    item["sending"] = value
            self._write(items)

    def mark_sending(self, item_id: str) -> None:
        """Written before the send: if the process dies now, the next start knows it may be a double."""
        self._set_sending(item_id, True)

    def remove(self, item_id: str) -> None:
        with exclusive(self.path.with_suffix(".lock")):
            self._write([i for i in self._read() if i["id"] != item_id])

    def _dropped(self, item: Dict[str, Any]) -> None:
        if self._dropped_hook is not None:
            self._dropped_hook(item)

    def items(self, app: str) -> List[Dict[str, Any]]:
        return [i for i in self._read() if i["app"] == app]

    def recover(self, app: str) -> None:
        """At a start: a question left over is dropped; the caller asks it anew (see chat_approvals)."""
        with exclusive(self.path.with_suffix(".lock")):
            items = self._read()
            kept = []
            for item in items:
                if item["app"] == app and item["kind"] == "question":
                    self._dropped(item)
                    continue
                kept.append(item)
            self._write(kept)

    def flush(
        self,
        app: str,
        send: Callable[[str, str, str], None],
        echo: Callable[[str], None] = lambda line: None,
        hold_news: bool = False,
    ) -> bool:
        """Sends the waiting messages of one app, in order. A message the app refuses for good is
        dropped with one line; a connection that was refused stops here, unmarked; any other
        failure stops here, marked: the next try says "(sent again)". News is left waiting while
        hold_news is set (quiet hours). True when all were sent."""
        with self._flushing:
            for item in self.items(app):
                if hold_news and item["kind"] == "news":
                    continue
                if item["kind"] == "question" and item["sending"]:
                    self.remove(item["id"])
                    self._dropped(item)
                    continue
                text = item["text"]
                if item["sending"]:
                    text = t("(sent again)") + "\n" + text
                else:
                    self.mark_sending(item["id"])
                try:
                    send(item["conversation"], text, item["thread"])
                except Exception as exc:
                    kind = verdict(exc)
                    if kind == REFUSED:
                        self.remove(item["id"])
                        echo(
                            t(
                                "{app} refused a message; it is dropped: {why}",
                                app=app,
                                why=str(exc)[:120],
                            )
                        )
                        LOG.warning("chat outbox: %s refused a message and it was dropped", app)
                        continue
                    if kind == NOT_SENT:
                        self._set_sending(item["id"], False)
                    return False  # Stays in order; tried again at the next flush.
                self.remove(item["id"])
            return True

    def deliver(
        self,
        app: str,
        send: Callable[[str, str, str], None],
        conversation: str,
        text: str,
        thread: str = "",
        kind: str = "reply",
        ref: Optional[Dict[str, str]] = None,
        echo: Callable[[str], None] = lambda line: None,
    ) -> bool:
        """Keeps the message, then sends what waits for this app in order. True when all were sent."""
        self.keep(app, conversation, text, thread, kind, ref)
        return self.flush(app, send, echo)


def waiting(app: Optional[str] = None) -> List[Dict[str, Any]]:
    """What waits to be sent, of one app or of all: the console and the terminal read it here."""
    box = Outbox()
    return [i for i in box._read() if app is None or i["app"] == app]


def clear(app: Optional[str] = None) -> int:
    """Throws away what waits to be sent, of one app or of all; the count. Only after the owner's yes."""
    box = Outbox()
    with exclusive(box.path.with_suffix(".lock")):
        items = box._read()
        keep = [i for i in items if app is not None and i["app"] != app]
        box._write(keep)
    return len(items) - len(keep)
