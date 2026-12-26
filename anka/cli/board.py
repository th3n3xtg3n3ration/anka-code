# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""One calm page over all projects of this user: what runs, what waits, what ended.

It reads only: the live files of running conversations and runs, the saved conversations and
the task queue of this computer. No model is asked. Titles are cleaned and secrets are hidden.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from anka.cli.language import t
from anka.conversation.session import SESSION_ID, SessionManager
from anka.execution.process import pid_alive
from anka.kernel.store import CANCELLED, FAILED, QUEUED, SUCCEEDED, TaskStore
from anka.screen.live import live_directory
from anka.screen.privacy import redact
from anka.workspace import config_root

MAX_LINES = 20
DAY_SECONDS = 24 * 3600
# A run that wrote nothing for this long is taken as gone, also when its pid is in use again.
LIVE_STALE_SECONDS = 12 * 3600
MAX_LIVE_FILES = 200
MAX_LIVE_BYTES = 1024 * 1024
MAX_SESSIONS = 100
MAX_TASKS = 300
TITLE_CHARS = 60
DETAIL_CHARS = 80

WAITS, RUNS, DONE = "waits", "runs", "done"
SIGN = {WAITS: "●", RUNS: "▸", DONE: "✓", FAILED: "✗"}
ORDER = {WAITS: 0, RUNS: 1, DONE: 2, FAILED: 2}


@dataclass
class Item:
    """One line of the page. ``what`` is an English text; ``detail`` is text from the user's files."""

    state: str
    title: str
    project: str
    workspace: str
    when: float
    what: str = ""
    detail: str = ""
    session_id: str = ""
    task_id: str = ""
    failed: bool = False


def _shown(value: Any, limit: int) -> str:
    """One line of plain text: no control characters, no secrets, at most ``limit`` characters."""
    text = "".join(char if char.isprintable() else " " for char in str(value or ""))
    return redact(" ".join(text.split()))[:limit]


def _stamp(text: Any) -> Optional[float]:
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        moment = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return moment.timestamp()


def _project(workspace: str) -> str:
    if not workspace:
        return "-"
    return _shown(Path(workspace).name or workspace, 60)


def _live_runs(now: float) -> List[Dict[str, Any]]:
    """The runs whose process is alive and that wrote lately; damaged or old files are skipped."""
    runs: List[Dict[str, Any]] = []
    try:
        places = sorted(live_directory().glob("*.json"))[:MAX_LIVE_FILES]
    except OSError:
        return runs
    for place in places:
        try:
            if place.is_symlink() or place.stat().st_size > MAX_LIVE_BYTES:
                continue
            data = json.loads(place.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        pid = data.get("pid")
        if isinstance(pid, bool) or not isinstance(pid, int) or not pid_alive(pid):
            continue
        updated = _stamp(data.get("updated_at"))
        if updated is None or now - updated > LIVE_STALE_SECONDS:
            continue
        session = data.get("session_id")
        workspace = data.get("workspace")
        waiting = data.get("waiting")
        runs.append(
            {
                "title": data.get("title") if isinstance(data.get("title"), str) else "",
                "workspace": workspace if isinstance(workspace, str) else "",
                "started": _stamp(data.get("started_at")) or updated,
                "session_id": session
                if isinstance(session, str) and re.fullmatch(SESSION_ID, session)
                else "",
                "waiting": waiting if isinstance(waiting, dict) else None,
            }
        )
    return runs


def is_open(session_id: str) -> bool:
    """Whether some console works on this conversation now, and would write it again."""
    return any(run["session_id"] == session_id for run in _live_runs(time.time()))


def _tasks(since: float) -> List[Item]:
    """Queued work of every project, and the work that ended since ``since``."""
    path = config_root() / "tasks.db"
    if not path.is_file():
        return []
    try:
        rows = TaskStore.open_read_only(path).recent(since, MAX_TASKS)
    except (sqlite3.Error, OSError, ValueError, KeyError):
        return []
    items: List[Item] = []
    for task in rows:
        title = _shown(task.description, TITLE_CHARS) or t("untitled")
        common = {
            "title": title,
            "project": _project(task.workspace),
            "workspace": task.workspace,
            "task_id": task.id,
        }
        if task.status == QUEUED:
            what = "waits for a free model" if task.wait_until is not None else "queued"
            when = task.created_at or 0.0
            items.append(Item(RUNS, what=what, when=when, **common))
        elif task.status in (SUCCEEDED, FAILED, CANCELLED) and task.finished_at is not None:
            if task.status == SUCCEEDED:
                items.append(Item(DONE, what="done", when=task.finished_at, **common))
            elif task.status == FAILED:
                detail = _shown(task.error, DETAIL_CHARS)
                items.append(
                    Item(
                        DONE,
                        what="failed",
                        detail=detail,
                        when=task.finished_at,
                        failed=True,
                        **common,
                    )
                )
            else:
                items.append(
                    Item(DONE, what="cancelled", when=task.finished_at, failed=True, **common)
                )
    return items


def _conversations(since: float) -> List[Item]:
    """Saved conversations of every project that were used since ``since``."""
    folder = config_root() / "sessions"
    if not folder.is_dir():
        return []
    try:
        found, _unreadable = SessionManager(folder).summaries("", "", MAX_SESSIONS)
    except OSError:
        return []
    return [
        Item(
            DONE,
            title=_shown(item.title or item.first_request, TITLE_CHARS) or t("untitled"),
            project=_project(item.workspace),
            workspace=item.workspace,
            when=item.updated,
            what="conversation",
            session_id=item.session_id,
        )
        for item in found
        if item.updated >= since
    ]


def gather(now: Optional[float] = None) -> List[Item]:
    """Running and waiting conversations and tasks first, then what ended in the last 24 hours."""
    now = time.time() if now is None else now
    runs = _live_runs(now)
    running = {run["session_id"] for run in runs if run["session_id"]}
    items: List[Item] = []
    for run in runs:
        common = {
            "title": _shown(run["title"], TITLE_CHARS) or t("untitled"),
            "project": _project(run["workspace"]),
            "workspace": run["workspace"],
            "when": run["started"],
            "session_id": run["session_id"],
        }
        waiting = run["waiting"]
        if waiting is None:
            items.append(Item(RUNS, what="running", **common))
            continue
        approval = waiting.get("kind") == "approval"
        what = "needs your yes:" if approval else "asks:"
        detail = _shown(waiting.get("text"), DETAIL_CHARS)
        items.append(Item(WAITS, what=what, detail=detail, **common))
    since = now - DAY_SECONDS
    items += _tasks(since)
    items += [item for item in _conversations(since) if item.session_id not in running]
    items.sort(key=lambda item: (ORDER[item.state], -item.when))
    return items


def _ago(now: float, when: float) -> str:
    seconds = max(0.0, now - when)
    if seconds < 60:
        return t("just now")
    if seconds < 3600:
        return t("{count} min ago", count=int(seconds // 60))
    return t("{count} h ago", count=int(seconds // 3600))


def _text(item: Item) -> str:
    """What the item says, one line, without the sign."""
    if item.what and item.detail:
        return f"{t(item.what)} {item.detail}"
    return t(item.what) if item.what else item.detail


def line(item: Item, now: Optional[float] = None) -> str:
    now = time.time() if now is None else now
    sign = SIGN[FAILED] if item.failed else SIGN[item.state]
    parts = [f"{sign} {item.title}", item.project, _ago(now, item.when)]
    text = _text(item)
    if text:
        parts.append(text)
    return " · ".join(parts)


def lines(items: List[Item], now: Optional[float] = None) -> List[str]:
    """The page as lines of text: at most MAX_LINES items, the rest as a count."""
    now = time.time() if now is None else now
    if not items:
        return [t("Nothing runs and nothing waits.")]
    out: List[str] = []
    if not any(item.state in (WAITS, RUNS) for item in items):
        out.append(t("Nothing runs and nothing waits."))
    out += [line(item, now) for item in items[:MAX_LINES]]
    if len(items) > MAX_LINES:
        out.append(t("… {count} more; see anka all --json", count=len(items) - MAX_LINES))
    return out


def resume_hint(item: Item) -> str:
    """How to go on with the item; never changes folder by itself."""
    if item.task_id:
        return f"anka queue show {item.task_id}"
    if item.session_id:
        return t(
            "cd {folder} && anka, then /resume {name}", folder=item.workspace, name=item.session_id
        )
    return ""


def as_json(items: List[Item], now: Optional[float] = None) -> str:
    now = time.time() if now is None else now
    data = []
    for item in items:
        entry = asdict(item)
        entry["state"] = item.state
        entry["sign"] = SIGN[FAILED] if item.failed else SIGN[item.state]
        entry["updated_at"] = datetime.fromtimestamp(item.when).astimezone().isoformat()
        entry["seconds_ago"] = int(max(0.0, now - item.when))
        entry["resume"] = resume_hint(item)
        entry.pop("when")
        data.append(entry)
    return json.dumps({"items": data}, ensure_ascii=False, indent=2)
