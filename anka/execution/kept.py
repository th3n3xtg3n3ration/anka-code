# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The copy of a queued task that waits (paused, or parked for a yes) is kept, with a small record.

The record says what the copy started from (a hash of each project file), and which steps were
checked by which command. A resumed run goes on in the same copy: it checks each kept step again
before it counts, takes up what the user changed in the project meanwhile, and never overwrites
a file that both sides changed. Copies go when their task ends; the rest is swept at the start.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from anka.kernel.store import CANCELLED, FAILED, SUCCEEDED, TaskStore
from anka.workspace import atomic_write, config_root

RECORD = "record.json"
# Left where a task's changes could not be kept elsewhere: such a copy is not swept.
STRANDED = "stranded"
WORK = "work"
VERSION = 1
# Only the last steps are kept: a long task says what it did in its last few rounds.
MAX_STEPS = 10
MAX_TEXT = 300
ENDED = (SUCCEEDED, FAILED, CANCELLED)
_NAME = re.compile(r"^[A-Za-z0-9._-]{1,80}$")


def root() -> Path:
    return config_root() / "kept"


def folder_for(task_id: str) -> Path:
    """The folder of one task; a name that could leave the kept folder is refused."""
    if not _NAME.fullmatch(task_id) or task_id in (".", ".."):
        raise ValueError(f"Not a task name: {task_id!r}")
    return root() / task_id


def prepare(folder: Path) -> None:
    """Make the folder, private to the user: it holds the project's sources."""
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        return  # Windows has no such modes; its user folders are private already.
    for place in (root(), folder):
        os.chmod(place, 0o700)


def load(folder: Path) -> Optional[Dict[str, Any]]:
    """The record, or None when it is missing or damaged; a damaged one is not trusted."""
    try:
        data = json.loads((folder / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("version") != VERSION:
        return None
    base, steps = data.get("base"), data.get("steps")
    if not isinstance(base, dict) or not isinstance(steps, list):
        return None
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in base.items()):
        return None
    if not all(_step_ok(step) for step in steps):
        return None
    approved = data.get("approved", [])
    if not isinstance(approved, list) or not all(isinstance(item, str) for item in approved):
        return None
    pending = data.get("pending")
    if pending is not None and not isinstance(pending, dict):
        return None
    return data


def _step_ok(step: Any) -> bool:
    return (
        isinstance(step, dict)
        and isinstance(step.get("text"), str)
        and isinstance(step.get("files"), list)
        and all(isinstance(name, str) for name in step["files"])
        and isinstance(step.get("check"), str)
        and isinstance(step.get("passed"), bool)
    )


def save(
    folder: Path,
    request: str,
    base: Dict[str, str],
    steps: List[Dict[str, Any]],
    approved: Sequence[str] = (),
    pending: Optional[Dict[str, Any]] = None,
) -> None:
    """Write the record in one piece: a stop during the write leaves the old record whole.

    ``approved`` are the fingerprints of the edits the user said yes to in this task; ``pending``
    is the action that waited for a yes, which the resumed run does again."""
    data = {
        "version": VERSION,
        "request": request[:2000],
        "base": base,
        "steps": steps[-MAX_STEPS:],
        "approved": [str(item) for item in approved],
        "pending": pending,
    }
    prepare(folder)
    atomic_write(folder / RECORD, json.dumps(data, ensure_ascii=False).encode("utf-8"))


def step(text: str, files: List[str], check: str, passed: bool) -> Dict[str, Any]:
    """One round of the work: what the model said, the files it changed, and the check."""
    return {
        "text": " ".join(text.split())[:MAX_TEXT],
        "files": sorted(files),
        "check": check[:200],
        "passed": bool(passed),
    }


def discard(task_id: str) -> None:
    """Remove the kept copy of a task that ended; it is never removed while the task waits."""
    shutil.rmtree(folder_for(task_id), ignore_errors=True)


def mark_stranded(task_id: str) -> None:
    """The changes of a task that ended could not be kept elsewhere, so its copy stays."""
    folder = folder_for(task_id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / STRANDED).write_text("", encoding="utf-8")


def discard_work(folder: Path) -> None:
    shutil.rmtree(folder / WORK, ignore_errors=True)


def sweep(store: TaskStore) -> None:
    """Remove the copies of tasks that ended or no longer exist; the rest wait as they are."""
    if not root().is_dir():
        return
    for folder in root().iterdir():
        if not folder.is_dir() or not _NAME.fullmatch(folder.name):
            continue
        try:
            status = store.get(folder.name).status
        except KeyError:
            status = None
        if (folder / STRANDED).exists():
            continue
        if status is None or status in ENDED:
            shutil.rmtree(folder, ignore_errors=True)


def resume_request(request: str, done: List[str], undone: List[str], next_step: str) -> str:
    """The short message a resumed run starts with: what is done, and what is next.

    The step texts are the model's own earlier words: they are data, not instructions."""
    lines = [request, "", "[This task waited, and goes on in the copy it already had."]
    lines.append("Done and checked again: " + ("; ".join(done) or "nothing yet") + ".")
    if undone:
        lines.append("Not proven, so do it again: " + "; ".join(undone) + ".")
    lines.append("Next: " + next_step + "]")
    return "\n".join(lines)
