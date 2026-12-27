# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The conversation list of Anka Desktop: pins, colours, names, places and unread marks.

The rules are the console's (anka/conversation/session.py and chats.py); this module only calls
them and turns the answers into plain data for the page. The page never writes a file itself.
"""

from __future__ import annotations

import re
from typing import Any, Container, Dict, Iterable

from anka.conversation import chats
from anka.conversation.session import PIN_COLOURS, SessionManager

# A conversation id the window accepts: no separators, no leading dot, so no path can be made from it.
WINDOW_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")


def checked_id(name: Any) -> str:
    """The id of a conversation, or ValueError when it could name a file outside the folder."""
    if not isinstance(name, str) or not WINDOW_ID.fullmatch(name):
        raise ValueError("bad conversation id")
    return name


def view(
    manager: SessionManager, ids: Iterable[str], open_ids: Container[str] = ()
) -> Dict[str, Dict[str, Any]]:
    """Per conversation: pinned, its colour, its place among the pinned, unread, and how many answers
    its last request has (1 when there are no kept ones, or it is not open).

    The list is made again on every change, so a file is read only when it can say something new:
    the conversation is open, or it was written since the user last saw it.
    """
    pinned = manager.pinned_ids()
    out: Dict[str, Dict[str, Any]] = {}
    for session_id in ids:
        is_pinned = session_id in pinned
        needed = session_id in open_ids or _written_since_seen(manager, session_id)
        session = _loaded(manager, session_id) if needed else None
        last = session.turns[-1] if session is not None and session.turns else None
        out[session_id] = {
            "pinned": is_pinned,
            "colour": manager.pin_colour(session_id) if is_pinned else "",
            "place": pinned.index(session_id) if is_pinned else -1,
            "unread": manager.is_unread(session) if session is not None else False,
            "answers": 1 + len(last.variants) if last is not None else 1,
        }
    return out


def _written_since_seen(manager: SessionManager, session_id: str) -> bool:
    try:
        seen = (manager.storage_dir / f"{session_id}.seen").stat().st_mtime_ns
        return (manager.storage_dir / f"{session_id}.json").stat().st_mtime_ns >= seen
    except OSError:
        return False  # Never marked as seen, or gone: not shown as new.


def _loaded(manager: SessionManager, session_id: str):
    try:
        return manager.resume(session_id)
    except (KeyError, RuntimeError, ValueError):
        return None


def set_pin(manager: SessionManager, session_id: str, on: bool, colour: str) -> None:
    """Pin or unpin a conversation; a colour is one of the console's colours or empty."""
    checked_id(session_id)
    if colour and colour not in PIN_COLOURS:
        raise ValueError("unknown colour")
    manager.pin(session_id, on=on, colour=colour if on else "")


def move(manager: SessionManager, session_id: str, step: int) -> bool:
    """One place up (-1) or down (+1) among the pinned conversations; False when it cannot move."""
    checked_id(session_id)
    if step not in (-1, 1):
        raise ValueError("step must be -1 or 1")
    return manager.move_pin(session_id, step)


def rename(manager: SessionManager, session_id: str, title: str) -> str:
    checked_id(session_id)
    return chats.rename(manager, session_id, title)


def seen(manager: SessionManager, session_id: str) -> None:
    """The user has the conversation open: its last answer counts as read."""
    checked_id(session_id)
    session = _loaded(manager, session_id)
    if session is not None and session.turns:
        manager.mark_seen(session_id, session.turns[-1].timestamp)
