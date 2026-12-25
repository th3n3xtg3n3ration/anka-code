"""Remember the last task of a project, so that the next request can build on it."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, List, Optional

from anka.execution.changes import FileChange
from anka.workspace import atomic_write, config_root, resolve_workspace_path

MAX_KEPT_BYTES = 20_000_000
MAX_KEPT_CHARS = 20_000
KEPT_REQUESTS = 10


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
                raise RuntimeError(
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


def _place(project: Path) -> Path:
    name = hashlib.sha256(str(project.resolve()).encode("utf-8")).hexdigest()[:16]
    return config_root() / "last-tasks" / f"{name}.json"


def remember(project: Path, task: LastTask) -> None:
    """Keep the task for ``recall``; one that is too large is forgotten."""
    place = _place(project)
    size = sum(len(item.before or b"") + len(item.after or b"") for item in task.changes)
    if size > MAX_KEPT_BYTES:
        forget(project)
        return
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
    place.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # It holds source code, like the conversations of the console; atomic_write makes it private.
    atomic_write(place, json.dumps(data).encode("utf-8"))


def forget(project: Path) -> None:
    _place(project).unlink(missing_ok=True)


def recall(project: Path) -> LastTask:
    try:
        data = json.loads(_place(project).read_text(encoding="utf-8"))
        changes = [
            FileChange(
                item["path"], _unpacked(item["before"]), _unpacked(item["after"]), item["mode"]
            )
            for item in data["changes"]
        ]
        # Versions before 0.20 kept no id.
        return LastTask(data["requests"], data["answer"], changes, data.get("id", ""))
    except FileNotFoundError:
        raise RuntimeError("There is no earlier task in this project to continue") from None
    except (OSError, ValueError, KeyError, TypeError, binascii.Error) as exc:
        raise RuntimeError(f"The last task cannot be read: {exc}") from exc


def _packed(data: Optional[bytes]) -> Optional[str]:
    return None if data is None else base64.b64encode(data).decode("ascii")


def _unpacked(text: Any) -> Optional[bytes]:
    return None if text is None else base64.b64decode(text, validate=True)
