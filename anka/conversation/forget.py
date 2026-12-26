# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Delete a conversation for good, also what other places kept of its text.

The files it changed stay as they are, and undo can still take those changes back: only the
request's words leave the restore points.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import List, Set

from anka.conversation.session import SessionManager
from anka.execution.checkpoint import CheckpointStore
from anka.workspace import atomic_write, config_root

DELETED = "(deleted conversation)"


class Open(RuntimeError):
    """The conversation is open in another console or window, which has to close it first."""

    def __init__(self) -> None:
        super().__init__("This conversation is open in another console")


def forget(manager: SessionManager, session_id: str) -> None:
    """Remove the conversation, its requests in the input history and in the restore points.

    Refused (Open) while another running process has it open: its work would go on without it.
    """
    if manager.open_elsewhere(session_id):
        raise Open
    try:
        session = SessionManager(manager.storage_dir).resume(session_id)
    except (KeyError, RuntimeError):
        pass  # Damaged: its file goes, and there are no requests to look for.
    else:
        requests = {turn.user_prompt for turn in session.turns}
        if session.workspace:
            _clean_restore_points(Path(session.workspace), requests)
        _clean_history(config_root() / "history", requests)
    manager.remove(session_id)


def _clean_restore_points(root: Path, requests: Set[str]) -> None:
    described = {" ".join(request.split())[:200] for request in requests}
    for folder in CheckpointStore(root)._list():
        path = folder / "manifest.json"
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
            if manifest.get("description") in described:
                manifest["description"] = DELETED
                atomic_write(path, json.dumps(manifest).encode("utf-8"))
        except (OSError, ValueError, AttributeError):
            continue  # A damaged one names nothing that could be shown.


def _clean_history(path: Path, requests: Set[str]) -> None:
    """Take the requests out of the input history: "# time", then each line with a "+"."""
    try:
        lines = path.read_bytes().decode("utf-8", errors="surrogateescape").splitlines(True)
    except OSError:
        return
    entries: List[List[str]] = [[]]
    for line in lines:
        if line.startswith("#") or not entries[-1]:
            entries.append([])
        entries[-1].append(line)
    kept = [entry for entry in entries if _typed(entry) not in requests]
    if len(kept) < len(entries):
        text = "".join(line for entry in kept for line in entry)
        atomic_write(path, text.encode("utf-8", errors="surrogateescape"))


def _typed(entry: List[str]) -> str:
    return "".join(line[1:] for line in entry if line.startswith("+")).rstrip("\n")
