# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The sessions board of the window: other open conversations, what waits for a yes, started sessions.

Only the window asks; every value goes to the page as text, and a yes or a no is the user's own
click. Work another conversation asked for is never started here: on a yes it is put in the message
box, and the user sends it from there, as their own words.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from anka.cli.language import t
from anka.conversation import inbox, presence, talk_tools
from anka.conversation.session import SessionManager
from anka.kernel.store import TaskStore


def board(
    manager: SessionManager, own: str, here: Set[str], store: Optional[TaskStore] = None
) -> Dict[str, Any]:
    """The board of one open conversation; ``here`` are the conversations this window has open itself."""
    others = [
        item
        for item in presence.live(manager)
        if item.session_id not in here and item.session_id != own
    ]
    labels = {item.session_id: item.label for item in others}
    return {
        "open": [
            {
                "session": item.session_id,
                "label": item.label[:60],
                "project": os.path.basename(item.project.rstrip("/\\")) or item.project,
                "busy": item.busy,
                "doing": item.doing[:80],
            }
            for item in others
        ],
        "cards": [
            {
                **card,
                "label": labels.get(card["from"], card["from"][-8:]) if card["from"] != own else "",
            }
            for card in inbox.cards(manager, own)
        ],
        "work": [
            {
                "id": item["id"],
                "from": labels.get(str(item.get("from", "")), str(item.get("from", ""))[-8:]),
                "text": str(item.get("text", ""))[:800],
            }
            for item in inbox.pending(manager, own)
        ],
        "started": _started(manager, own, store),
    }


def _started(manager: SessionManager, own: str, store: Optional[TaskStore]) -> List[Dict[str, Any]]:
    out = []
    titles = talk_tools.started_titles(manager, own)
    for task, title in titles.items():
        status = ""
        if store is not None:
            try:
                status = store.get(task).status
            except KeyError:
                status = "gone"
        out.append({"id": task, "title": title or task, "status": status})
    return out


def answer_work(
    manager: SessionManager, own: str, item: str, yes: bool, store: Optional[TaskStore] = None
) -> Dict[str, Any]:
    """The user's yes or no to work another conversation asked for; a yes returns the words for the box."""
    if not yes:
        inbox.refuse(manager, own, item)
        return {"text": ""}
    data = inbox.accept(manager, own, item)
    inbox.conclude(manager, own, item, "taken by its user; the words are sent from its message box")
    return {"text": str(data.get("text", ""))}


def own_task(manager: SessionManager, own: str, task: str) -> None:
    """Refuse a task this conversation did not start: its ID is not this conversation's to use."""
    if task not in talk_tools.started_titles(manager, own):
        raise ValueError(t("This conversation did not start that task"))


def after(
    manager: SessionManager,
    own: str,
    store: TaskStore,
    workspace: Path,
    task: str,
    text: str,
    budget: float = 5.0,
) -> str:
    """Queue the user's own words to start once a task this conversation started has succeeded.

    A task another conversation started is refused: its ID is not this conversation's to chain on.
    """
    own_task(manager, own, task)
    words = text.strip()
    if not words:
        raise ValueError(t("The task is empty"))
    return store.submit(workspace, words, budget, after=task).id


def stop(manager: SessionManager, own: str, name: str, store: TaskStore) -> str:
    """Ask a session this conversation started to stop; any other is refused by talk_tools."""
    return talk_tools.stop(manager, own, name, store)
