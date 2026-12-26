# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
Read-only data collectors for the Anka screen.

Everything here only reads: the live files of running conversations, the task
queue (opened read-only), session files, spec folders and the git state. Provider
credentials and config files are never read or returned.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from anka import __version__
from anka.agent import properties
from anka.agent.specs import FILES, SpecError, find_specs
from anka.cli.language import current as current_language
from anka.cli.language import t
from anka.conversation.session import SessionManager
from anka.execution.followup import kept as kept_tasks
from anka.execution.followup import recall
from anka.kernel.store import TaskStore
from anka.screen.changes import collect as collect_changes
from anka.screen.changes import is_repository
from anka.screen.live import LIVE_FOLDER
from anka.screen.privacy import clean_text, redact
from anka.screen.texts import TEXTS
from anka.workspace import config_root

MAX_SESSIONS = 20
MAX_TURNS_PER_SESSION = 6
MAX_PROMPT_CHARS = 300
MAX_SESSION_FILE_BYTES = 5 * 1024 * 1024
MAX_LIVE_FILES = 50
MAX_TASKS_PER_COLUMN = 30
MAX_SPECS = 50
MAX_SPEC_TASKS = 200
MAX_SPEC_CHARS_PER_FILE = 50_000
MAX_SPEC_CHARS_TOTAL = 200_000
MAX_SPEC_FILE_BYTES = 1024 * 1024

# Queue statuses, as the page shows them in four columns.
COLUMNS = {
    "queued": "waiting",
    "running": "working",
    "succeeded": "done",
    "cancelled": "done",
    "failed": "failed",
}


def _clip(text: str, limit: int) -> Tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit], True


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _iso(stamp: Any) -> str:
    try:
        return datetime.fromtimestamp(float(stamp), timezone.utc).isoformat()
    except (TypeError, ValueError, OSError, OverflowError):
        return ""


def _shown(text: Any, limit: int) -> str:
    """Text for the page: no control characters, no secrets, at most ``limit`` characters."""
    value = clean_text(str(text or ""), limit * 2)
    value, _ = _clip(redact(value), limit)
    return value


def _as_number(value: Any) -> float:
    if isinstance(value, bool):
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    return 0.0


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":  # Signal 0 would be a console event there, so ask the system instead.
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # type: ignore[attr-defined]
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)  # type: ignore[attr-defined]
        return bool(handle)
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, OverflowError):
        return False
    return True


class ScreenData:
    """Collects the read-only snapshot served by the screen API."""

    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace.expanduser().resolve()
        self.config = config_root()
        self.sessions_dir = self.config / "sessions"
        self.tasks_path = self.config / "tasks.db"

    # ----- overview -------------------------------------------------------

    def overview(self) -> Dict[str, Any]:
        return {
            "generated_at": _now_iso(),
            "anka_version": __version__,
            "language": current_language(),
            "workspace_name": _shown(self.workspace.name or str(self.workspace), 120),
            "workspace": _shown(str(self.workspace), 500),
            "is_git_repository": is_repository(self.workspace),
            "last_task": self._last_task(),
            "texts": {key: t(english) for key, english in TEXTS.items()},
        }

    def _last_task(self) -> Optional[Dict[str, Any]]:
        try:
            task = recall(self.workspace)
        except RuntimeError:
            return None
        return {
            "requests": [_shown(text, MAX_PROMPT_CHARS) for text in task.requests[-3:]],
            "files": [_shown(change.path, 500) for change in task.changes[:50]],
            "kept": len(kept_tasks(self.workspace)),
        }

    # ----- running work ---------------------------------------------------

    def live(self) -> Dict[str, Any]:
        """The conversations running now in this project; those of dead processes are left out."""
        folder = self.config / LIVE_FOLDER
        runs: List[Dict[str, Any]] = []
        try:
            places = sorted(folder.glob("*.json"))
        except OSError:
            places = []
        for place in places[:MAX_LIVE_FILES]:
            run = self._load_live(place)
            if run is not None:
                runs.append(run)
        runs.sort(key=lambda run: run.get("started_at") or "", reverse=True)
        return {"runs": runs}

    def _load_live(self, place: Path) -> Optional[Dict[str, Any]]:
        try:
            if place.is_symlink() or place.stat().st_size > 1024 * 1024:
                return None
            data = json.loads(place.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or not _pid_alive(int(_as_number(data.get("pid")))):
            return None
        if data.get("workspace") != str(self.workspace):
            return None
        plan = [
            {"step": _shown(item.get("step"), 300), "status": _shown(item.get("status"), 40)}
            for item in data.get("plan", [])[:60]
            if isinstance(item, dict)
        ]
        waiting = data.get("waiting")
        return {
            "title": _shown(data.get("title"), MAX_PROMPT_CHARS),
            "mode": _shown(data.get("mode"), 40),
            "model": _shown(data.get("model"), 120),
            "started_at": _shown(data.get("started_at"), 40),
            "updated_at": _shown(data.get("updated_at"), 40),
            "plan": plan,
            "current_tool": _shown(data.get("current_tool"), 80),
            "current_target": _shown(data.get("current_target"), 300),
            "current_label": _shown(data.get("current_label"), 200),
            "waiting": (
                {
                    "kind": _shown(waiting.get("kind"), 20),
                    "about": _shown(waiting.get("about"), 40),
                    "text": _shown(waiting.get("text"), 300),
                }
                if isinstance(waiting, dict)
                else None
            ),
            "changed_files": [_shown(p, 500) for p in data.get("changed_files", [])[:200]],
            "subagents": [
                {
                    "name": _shown(a.get("name"), 40),
                    "task": _shown(a.get("task"), 120),
                    "status": _shown(a.get("status"), 20),
                }
                for a in data.get("subagents", [])[:20]
                if isinstance(a, dict)
            ],
            "cost_usd": _as_number(data.get("cost_usd")),
        }

    # ----- task queue ----------------------------------------------------

    def queue(self) -> Dict[str, Any]:
        """The tasks of this project in four columns; the queue is only read, never changed."""
        columns: Dict[str, List[Dict[str, Any]]] = {
            "waiting": [],
            "working": [],
            "done": [],
            "failed": [],
        }
        if not self.tasks_path.is_file():
            return {"available": False, "columns": columns, "note": ""}
        try:
            rows = TaskStore.open_read_only(self.tasks_path).list(self.workspace, limit=200)
        except (sqlite3.Error, OSError, ValueError, KeyError) as exc:
            return {"available": False, "columns": columns, "note": _shown(exc, 200)}
        for record in reversed(rows):  # Newest first in every column.
            column = COLUMNS.get(record.status, "failed")
            if len(columns[column]) >= MAX_TASKS_PER_COLUMN:
                continue
            columns[column].append(
                {
                    "id": _shown(record.id, 40),
                    "description": _shown(record.description, MAX_PROMPT_CHARS),
                    "status": _shown(record.status, 20),
                    "attempts": int(_as_number(record.attempts)),
                    "budget_usd": _as_number(record.budget_usd),
                    "created_at": _iso(record.created_at),
                    "finished_at": _iso(record.finished_at),
                    "error": _shown(record.error, 300),
                    "repeated": bool(record.repeated),
                }
            )
        return {"available": True, "columns": columns, "note": ""}

    # ----- sessions ------------------------------------------------------

    def sessions(self) -> Dict[str, Any]:
        """The saved conversations of this project only, with their cost."""
        manager = SessionManager(self.sessions_dir)
        found, _unreadable = manager.summaries(str(self.workspace), "", MAX_SESSIONS, strict=True)
        sessions: List[Dict[str, Any]] = []
        for summary in found:
            try:
                session = manager.resume(summary.session_id)
            except (KeyError, RuntimeError, ValueError, OSError):
                continue
            if self._too_big(summary.session_id):
                continue
            turns = session.turns[-MAX_TURNS_PER_SESSION:]
            sessions.append(
                {
                    "session_id": _shown(summary.session_id, 80),
                    "title": _shown(summary.title, 200),
                    "first_request": _shown(summary.first_request, 200),
                    "model_name": _shown(session.model_name, 120),
                    "created_at": _shown(session.created_at, 40),
                    "updated_at": _iso(summary.updated),
                    "turn_count": len(session.turns),
                    "total_tokens": int(_as_number(session.total_tokens)),
                    "total_cost_usd": _as_number(session.total_cost_usd),
                    "recent_turns": [
                        {
                            "timestamp": _shown(turn.timestamp, 40),
                            "prompt": _shown(turn.user_prompt, MAX_PROMPT_CHARS),
                            "cost_usd": _as_number(turn.cost_usd),
                        }
                        for turn in reversed(turns)
                    ],
                }
            )
        total = sum(item["total_cost_usd"] for item in sessions)
        return {"sessions": sessions, "total_cost_usd": total}

    def _too_big(self, session_id: str) -> bool:
        try:
            return (
                self.sessions_dir / f"{session_id}.json"
            ).stat().st_size > MAX_SESSION_FILE_BYTES
        except OSError:
            return True

    # ----- file changes --------------------------------------------------

    def changes(self) -> Dict[str, Any]:
        return collect_changes(self.workspace)

    # ----- specs ---------------------------------------------------------

    def specs(self) -> Dict[str, Any]:
        items: List[Dict[str, Any]] = []
        budget = MAX_SPEC_CHARS_TOTAL
        for spec in find_specs(self.workspace)[:MAX_SPECS]:
            documents: List[Dict[str, Any]] = []
            tasks: List[Dict[str, Any]] = []
            done, total, error = 0, 0, ""
            for file in FILES:
                try:
                    path = spec.path(file)
                    if not path.is_file() or path.stat().st_size > MAX_SPEC_FILE_BYTES:
                        continue
                    text = spec.read(file)
                except (SpecError, OSError):
                    continue
                text, cut = _clip(redact(text), min(MAX_SPEC_CHARS_PER_FILE, max(budget, 0)))
                budget -= len(text)
                documents.append({"file": file, "content": text, "truncated": cut})
            try:
                plan = spec.plan()
                done, total = plan.progress
                for task in list(plan.tasks.values())[:MAX_SPEC_TASKS]:
                    tasks.append(
                        {
                            "number": _shown(task.number, 20),
                            "title": _shown(task.title, 200),
                            "done": bool(task.done),
                            "optional": bool(task.optional),
                            "parts": len(task.parts),
                            "requirements": [_shown(n, 20) for n in task.requirements[:20]],
                        }
                    )
            except SpecError as exc:
                error = _shown(exc.text, 200)
            items.append(
                {
                    "name": _shown(spec.name, 80),
                    "relative": _shown(spec.relative(), 200),
                    "missing": [file for file in FILES if not spec.path(file).is_file()],
                    "done": done,
                    "total": total,
                    "tasks": tasks,
                    "documents": documents,
                    "error": error,
                    "properties": _properties(spec),
                }
            )
        return {"specs": items}


def _properties(spec: Any) -> Optional[Dict[str, Any]]:
    """The last property check of a spec, with its time and whether the files changed since."""
    stored = properties.load(spec)
    if stored is None:
        return None
    return {
        "checked_at": _shown(stored.checked_at, 40),
        "out_of_date": properties.out_of_date(spec, stored),
        "spent": round(float(stored.spent), 4),
        "results": [
            {
                "number": _shown(str(item.get("number", "")), 20),
                "title": _shown(str(item.get("title", "")), 200),
                "verdict": _shown(str(item.get("verdict", "")), 40),
                "why": _shown(str(item.get("why", "")), 300),
                "input": _shown(str(item.get("input", "")), 300),
                "caught": int(item.get("caught", 0) or 0),
                "tried": int(item.get("tried", 0) or 0),
            }
            for item in stored.results[:MAX_SPECS]
        ],
    }
