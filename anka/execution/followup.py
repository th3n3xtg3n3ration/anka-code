# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Remember the recent tasks of a project, so that the next request can build on one."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, List, Optional

from anka.execution.changes import FileChange
from anka.workspace import atomic_write, config_root, resolve_workspace_path

MAX_KEPT_BYTES = 20_000_000
MAX_KEPT_CHARS = 20_000
KEPT_REQUESTS = 10
# How many tasks of a project can be continued, and how much room they may take together.
KEPT_TASKS = 8
MAX_ALL_BYTES = 60_000_000
LATEST = "latest"
ID = re.compile(r"[0-9a-f]{16}")


class GoneError(RuntimeError):
    """What someone wants to continue is not kept any more, or the project has moved on."""


@dataclass
class LastTask:
    requests: List[str]
    answer: str
    # All that these requests changed together, whether or not it was applied.
    changes: List[FileChange]
    # Tells whether this is still the task that someone wants to continue.
    id: str = field(default_factory=lambda: secrets.token_hex(8))

    def as_context(self, request: str) -> str:
        """Put the new request after what came before it."""
        earlier = "\n\n".join(f"The user asked: {text}" for text in self.requests)
        files = ", ".join(change.path for change in self.changes)
        state = f"\n\nThe files already contain your changes: {files}." if files else ""
        return (
            f"[Earlier in this conversation]\n{earlier}\n\nYou answered: {self.answer}{state}\n"
            f"[The user's next message; change what it asks for and keep the rest]\n{request}"
        )

    def put_into(self, root: Path) -> List[str]:
        """Bring a copy of the project to where the last task ended; return its files."""
        for change in self.changes:
            target = resolve_workspace_path(root, change.path)
            now = target.read_bytes() if target.is_file() else None
            if now == change.after:
                continue  # Applied meanwhile.
            if now != change.before:
                raise GoneError(
                    f"{change.path} was changed since the last task, so it cannot be continued"
                )
            if change.after is None:
                target.unlink()
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(change.after)
            if change.before is None:
                target.chmod(change.mode)
        return [change.path for change in self.changes]


def _folder(project: Path) -> Path:
    name = hashlib.sha256(str(project.resolve()).encode("utf-8")).hexdigest()[:16]
    return config_root() / "last-tasks" / name


def _old_place(project: Path) -> Path:
    """Where versions before 0.23 kept the one task they remembered."""
    return _folder(project).with_suffix(".json")


def new_id() -> str:
    return secrets.token_hex(8)


def remember(project: Path, task: LastTask) -> bool:
    """Keep the task for ``recall``; one that is too large is forgotten, which returns False.

    Older ones stay too, within ``KEPT_TASKS`` and ``MAX_ALL_BYTES``.
    """
    folder = _folder(project)
    size = sum(len(item.before or b"") + len(item.after or b"") for item in task.changes)
    # Whatever happens, "the last task" must never mean an older one by mistake.
    (folder / LATEST).unlink(missing_ok=True)
    _old_place(project).unlink(missing_ok=True)
    if size > MAX_KEPT_BYTES or not ID.fullmatch(task.id):
        return False
    data = {
        "id": task.id,
        "requests": [text[:MAX_KEPT_CHARS] for text in task.requests[-KEPT_REQUESTS:]],
        "answer": task.answer[:MAX_KEPT_CHARS],
        "changes": [
            {
                "path": item.path,
                "before": _packed(item.before),
                "after": _packed(item.after),
                "mode": item.mode,
            }
            for item in task.changes
        ],
    }
    for place in (folder.parent, folder):
        place.mkdir(parents=True, exist_ok=True, mode=0o700)
    # It holds source code, like the conversations of the console; atomic_write makes it private.
    atomic_write(folder / f"{task.id}.json", json.dumps(data).encode("utf-8"))
    atomic_write(folder / LATEST, task.id.encode("ascii"))
    count, total = 0, 0
    for place in _newest_first(folder):
        count, total = count + 1, total + _size(place)
        if place.stem != task.id and (count > KEPT_TASKS or total > MAX_ALL_BYTES):
            place.unlink(missing_ok=True)
    return True


def _newest_first(folder: Path) -> List[Path]:
    def age(place: Path) -> Any:
        try:
            return (-place.stat().st_mtime_ns, place.name)
        except OSError:
            return (0, place.name)

    try:
        return sorted(
            (place for place in folder.glob("*.json") if ID.fullmatch(place.stem)), key=age
        )
    except OSError:
        return []


def _size(place: Path) -> int:
    try:
        return place.stat().st_size
    except OSError:
        return 0


def forget(project: Path) -> None:
    """Drop everything that is kept for a project."""
    folder = _folder(project)
    for place in [*_newest_first(folder), folder / LATEST, _old_place(project)]:
        place.unlink(missing_ok=True)


def kept(project: Path) -> List[str]:
    """The ids that can be continued, newest first."""
    return [place.stem for place in _newest_first(_folder(project))]


def recall(project: Path, wanted: str = "") -> LastTask:
    """Return the last task of a project, or the recent one that ``wanted`` names."""
    folder = _folder(project)
    try:
        if wanted:
            # The id becomes a file name, so it must look like one of ours.
            if not ID.fullmatch(wanted) or not (folder / f"{wanted}.json").is_file():
                old = _read(_old_place(project)) if _old_place(project).is_file() else None
                if old is not None and old.id == wanted:
                    return old
                raise GoneError(
                    f"Task {wanted[:40]!r} is not among the recent tasks of this project, "
                    "so it cannot be continued"
                )
            return _read(folder / f"{wanted}.json")
        try:
            latest = (folder / LATEST).read_text(encoding="ascii").strip()
        except FileNotFoundError:
            return _read(_old_place(project))
        if not ID.fullmatch(latest):
            raise ValueError("its name is damaged")
        return _read(folder / f"{latest}.json")
    except FileNotFoundError:
        raise RuntimeError("There is no earlier task in this project to continue") from None
    except (OSError, ValueError, KeyError, TypeError, binascii.Error) as exc:
        raise RuntimeError(f"The last task cannot be read: {exc}") from exc


def _read(place: Path) -> LastTask:
    data = json.loads(place.read_text(encoding="utf-8"))
    changes = [
        FileChange(item["path"], _unpacked(item["before"]), _unpacked(item["after"]), item["mode"])
        for item in data["changes"]
    ]
    # Versions before 0.20 kept no id.
    return LastTask(data["requests"], data["answer"], changes, data.get("id", ""))


def _packed(data: Optional[bytes]) -> Optional[str]:
    return None if data is None else base64.b64encode(data).decode("ascii")


def _unpacked(text: Any) -> Optional[bytes]:
    return None if text is None else base64.b64decode(text, validate=True)
