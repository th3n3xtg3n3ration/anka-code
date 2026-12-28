# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""One short page about a project since the user was last here.

It only reads the queue, the specs, the running conversations and the saved conversations of
this project. The one thing it writes is the note of when the user was last here.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from anka.agent import choices
from anka.agent.specs import find_specs, load_state
from anka.cli import pr_review_watch
from anka.cli.free_notes import wait_text
from anka.cli.language import t
from anka.conversation.session import ConversationSession, SessionManager
from anka.kernel.store import (
    CANCELLED,
    FAILED,
    QUEUED,
    RUNNING,
    SUCCEEDED,
    TaskRecord,
    TaskStore,
)
from anka.screen.data import ScreenData
from anka.screen.privacy import redact
from anka.workspace import atomic_write, config_root

MAX_LINES = 25
MAX_SESSIONS = 20
MAX_SESSION_BYTES = 5 * 1024 * 1024
MAX_TASKS = 200
MAX_NAMES = 5
TEXT_CHARS = 160
UNITS = {"m": 60, "h": 3600, "d": 86400, "w": 7 * 86400}

WAITS, DECIDED, FINISHED = "waits", "decided", "finished"
SECTIONS = ((WAITS, "Waits for you"), (DECIDED, "Decided without you"), (FINISHED, "Finished"))
# Where the rest of a section is shown in full.
MORE = {WAITS: "anka queue list", DECIDED: "anka queue list", FINISHED: "anka queue list"}


def _shown(value: Any, limit: int = TEXT_CHARS) -> str:
    """One line of plain text: no control characters, no secrets, at most ``limit`` characters."""
    text = "".join(char if char.isprintable() else " " for char in str(value or ""))
    return redact(" ".join(text.split()))[:limit]


def _entry(section: str, text: str, ident: str = "", command: str = "", number: int = 0) -> Dict:
    return {
        "section": section,
        "text": text,
        "id": ident,
        "command": command,
        "number": number or None,
    }


def _note_path(root: Path) -> Path:
    key = hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()[:16]
    return config_root() / "away" / f"{key}.json"


def last_visit(root: Path) -> Optional[float]:
    """When the user last sent a request in this project's console, or None when not known."""
    try:
        data = json.loads(_note_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    seen = data.get("seen") if isinstance(data, dict) else None
    if isinstance(seen, bool) or not isinstance(seen, (int, float)):
        return None
    return float(seen)


def note_visit(root: Path) -> None:
    """Note that the user is here now. The page works without the note, so a failure is ignored."""
    path = _note_path(root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        atomic_write(path, json.dumps({"seen": time.time()}).encode("utf-8"))
    except OSError:
        pass


def _stamp(text: Any) -> Optional[float]:
    """Seconds since 1970 of an ISO time; one without a zone is taken as this computer's time."""
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        moment = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return moment.timestamp()


def _after(stamp: Optional[float], since: Optional[float]) -> bool:
    """True when something stamped ``stamp`` happened after ``since`` (None means: ever)."""
    if since is None:
        return True
    return stamp is not None and stamp >= since


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def parse_since(text: str, now: Optional[float] = None) -> float:
    """A time such as 3h, 2d, yesterday, today, or a date with an optional clock time."""
    now = time.time() if now is None else now
    word = text.strip().lower()
    found = re.fullmatch(r"(\d{1,4})\s*([mhdw])", word)
    if found:
        return now - int(found.group(1)) * UNITS[found.group(2)]
    midnight = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
    if word == "today":
        return midnight.timestamp()
    if word == "yesterday":
        return (midnight - timedelta(days=1)).timestamp()
    stamp = _stamp(text)
    if stamp is None:
        raise ValueError(
            t("Use a time such as 3h, 2d, yesterday, or a date such as 2026-12-25 09:00")
        )
    return stamp


def _sessions(root: Path) -> List[ConversationSession]:
    """The saved conversations of this project, newest first; the others are never read."""
    folder = config_root() / "sessions"
    manager = SessionManager(folder)
    try:
        found, _unreadable = manager.summaries(str(root), "", MAX_SESSIONS, strict=True)
    except OSError:
        return []
    sessions: List[ConversationSession] = []
    for summary in found:
        try:
            if (folder / f"{summary.session_id}.json").stat().st_size > MAX_SESSION_BYTES:
                continue
            sessions.append(manager.resume(summary.session_id))
        except (KeyError, RuntimeError, ValueError, OSError):
            continue
    return sessions


def visit_since(root: Path) -> Optional[float]:
    """Since when the page counts by default: the last visit, else the last request kept."""
    seen = last_visit(root)
    if seen is not None:
        return seen
    stamps = [_stamp(turn.timestamp) for session in _sessions(root) for turn in session.turns]
    known = [stamp for stamp in stamps if stamp is not None]
    return max(known) if known else None


def _proof(result: Dict[str, Any]) -> str:
    """What the stored result says was run and changed; nothing beyond it."""
    parts = []
    names = ", ".join(_shown(name, 80) for name in (result.get("validation_commands") or [])[:3])
    validation = result.get("validation")
    if validation == "passed":
        parts.append(t("tests passed: {names}", names=names) if names else t("tests passed"))
    elif validation == "failed":
        parts.append(t("tests failed: {names}", names=names) if names else t("tests failed"))
    else:
        parts.append(t("no test ran"))
    files = [_shown(name, 120) for name in result.get("files") or []]
    if files:
        more = f" +{len(files) - MAX_NAMES}" if len(files) > MAX_NAMES else ""
        parts.append(t("changed: {names}", names=", ".join(files[:MAX_NAMES]) + more))
    else:
        parts.append(t("no file changed"))
    cost = _number(result.get("cost_usd"))
    if cost is not None:
        parts.append(t("cost ${cost}", cost=f"{cost:.4f}"))
    return " · ".join(parts)


def last_work(report: Any) -> str:
    """What the last request of this conversation changed, and whether its tests passed; or ''.

    The console keeps the report of its own request: work done in the conversation is not
    a finished task, so the page would otherwise say that nothing was done.
    """
    changed = list(getattr(report, "changed", None) or [])
    if not changed:
        return ""
    validation = getattr(report, "validation", None)
    result = {
        "files": changed,
        "validation": validation.status.value if validation is not None else None,
        "validation_commands": list(validation.commands) if validation is not None else [],
    }
    return t("Last in this conversation: {proof}", proof=_proof(result))


def _queue(root: Path, since: Optional[float]) -> List[Dict[str, Any]]:
    path = config_root() / "tasks.db"
    if not path.is_file():
        return []
    try:
        rows = TaskStore.open_read_only(path).list(root, limit=MAX_TASKS)
    except (sqlite3.Error, OSError, ValueError, KeyError):
        return []
    entries: List[Dict[str, Any]] = []
    for task in rows:
        entries += _queued_entries(task, since)
    return entries


def _queued_entries(task: TaskRecord, since: Optional[float]) -> List[Dict[str, Any]]:
    name = _shown(task.description, 120)
    command = f"anka queue show {task.id}"
    if task.status in (QUEUED, RUNNING):
        if task.wait_until is not None:
            return [_entry(WAITS, f"{name} · {wait_text(task.wait_until)}", task.id, MORE[WAITS])]
        if task.interrupted and task.status == QUEUED:
            text = t("interrupted, runs again: {task}", task=name)
            return [_entry(WAITS, text, task.id, command)]
        return []
    if not _after(task.finished_at, since):
        return []
    entries = [
        _entry(DECIDED, f"{task.id}: {_shown(choice.text())}", task.id, command)
        for choice in choices.from_dicts(task.result.get("choices") or [])
    ]
    if task.status == SUCCEEDED:
        proof = _proof(task.result)
        prefix = f"{t('repeated')}: " if task.repeated else ""
        entries.append(_entry(FINISHED, f"{prefix}{name} · {proof}", task.id, command))
    elif task.status == FAILED:
        reason = _shown(task.error or task.result.get("failure") or t("no reason was stored"))
        text = t("failed: {task}: {reason}", task=name, reason=reason)
        entries.append(_entry(WAITS, text, task.id, command))
    elif task.status == CANCELLED:
        entries.append(_entry(FINISHED, t("cancelled: {task}", task=name), task.id, command))
    return entries


def _specs(root: Path, since: Optional[float]) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    try:
        found = find_specs(root)
    except OSError:
        return entries
    for spec in found:
        tasks = load_state(spec).get("tasks")
        for number, record in tasks.items() if isinstance(tasks, dict) else []:
            if not isinstance(record, dict):
                continue
            label = t(
                "spec {name}, task {number}", name=_shown(spec.name, 80), number=_shown(number, 20)
            )
            if record.get("failed"):
                if _after(_number(record.get("failed_at")), since):
                    entries.append(_entry(WAITS, t("failed: {task}", task=label)))
                continue
            if not _after(_number(record.get("finished_at")), since):
                continue
            names = ", ".join(_shown(name, 80) for name in (record.get("tests") or [])[:3])
            proof = t("tests ran: {names}", names=names) if names else t("no test ran")
            entries.append(_entry(FINISHED, f"{label} · {proof}"))
    return entries


def _reviews(root: Path, since: Optional[float]) -> List[Dict[str, Any]]:
    """The reviews `/when reviews` made of new pull requests, as they were written."""
    entries: List[Dict[str, Any]] = []
    for item in pr_review_watch.recorded(root):
        if not _after(_number(item.get("at")), since):
            continue
        number = _shown(item.get("number"), 20)
        text = t(
            "pull request {number}: {summary}", number=number, summary=_shown(item.get("text"))
        )
        entries.append(_entry(FINISHED, text, number=_number_or_zero(number)))
    return entries


def _number_or_zero(text: str) -> int:
    return int(text) if text.isdigit() else 0


def _live(root: Path) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for run in ScreenData(root).live()["runs"]:
        waiting = run.get("waiting")
        if waiting:
            title = _shown(run.get("title") or "", 80)
            text = t(
                "waiting for you: {task}: {text}", task=title, text=_shown(waiting.get("text"))
            )
            entries.append(_entry(WAITS, text))
    return entries


def _console(sessions: List[ConversationSession], current: str, since: Optional[float]) -> List:
    """The choices of the conversations; only the last ones of the open conversation can change."""
    entries: List[Dict[str, Any]] = []
    for session in sessions:
        last = next((turn for turn in reversed(session.turns) if turn.choices), None)
        for turn in session.turns:
            if not turn.choices or not _after(_stamp(turn.timestamp), since):
                continue
            items = choices.from_dicts(turn.choices)
            here = session.session_id == current and turn is last
            for number, item in enumerate(items, start=1):
                text = _shown(item.text())
                if here:
                    entries.append(
                        _entry(DECIDED, f"{number}. {text}", "", f"/choices {number}", number)
                    )
                else:
                    entries.append(_entry(DECIDED, text))
    return entries


def gather(
    root: Path, since: Optional[float], session_id: str = "", talks: bool = True
) -> Dict[str, List]:
    """What finished, was decided, or waits for the user in this project since ``since``.

    ``session_id`` is the conversation open in the console; only its last choices can be changed.
    Without ``talks`` the saved conversations, which only tell what was decided, are not read.
    """
    root = root.expanduser().resolve()
    sessions = _sessions(root) if talks else []
    found: Dict[str, List] = {WAITS: [], DECIDED: [], FINISHED: []}
    entries = _queue(root, since) + _specs(root, since) + _live(root) + _reviews(root, since)
    entries += _console(sessions, session_id, since)
    for entry in entries:
        found[entry["section"]].append(entry)
    return found


def _when(since: float) -> str:
    return datetime.fromtimestamp(since).strftime("%Y-%m-%d %H:%M")


def lines(found: Dict[str, List], since: Optional[float]) -> List[str]:
    """The page as lines of text, most important first, at most MAX_LINES."""
    if not any(found[section] for section, _ in SECTIONS):
        if since is None:
            return [t("Nothing finished or waiting for you.")]
        return [t("Nothing finished or waiting for you since {when}.", when=_when(since))]
    if since is None:
        out = [t("Everything this project still keeps:")]
    else:
        out = [t("Since {when}:", when=_when(since))]
    room = MAX_LINES - len(out)
    skipped = 0
    for section, title in SECTIONS:
        items = found[section]
        if not items:
            continue
        if room < 3:  # A title, one item and the line that says how many more there are.
            skipped += len(items)
            continue
        out.append(t(title) + ":")
        room -= 1
        take = min(len(items), room)
        if take < len(items):
            take = max(take - 1, 0)
        out += [f"  {item['text']}" for item in items[:take]]
        room -= take
        if take < len(items):
            rest = len(items) - take
            out.append(t("  … {count} more; see {command}", count=rest, command=MORE[section]))
            room -= 1
    if skipped:
        out.append(t("… {count} more; see anka away --json", count=skipped))
    return out


def arrival(root: Path, since: Optional[float]) -> str:
    """One line for the console when something finished or waits since the last visit; or ''."""
    found = gather(root, since, talks=False)  # The console opens at once.
    waits, finished = len(found[WAITS]), len(found[FINISHED])
    if not waits and not finished:
        return ""
    return t(
        "Since your last visit: {finished} finished, {waits} waiting for you. See /away.",
        finished=finished,
        waits=waits,
    )


def as_json(found: Dict[str, List], since: Optional[float]) -> str:
    stamp = datetime.fromtimestamp(since).astimezone().isoformat() if since is not None else None
    data = {"since": stamp, WAITS: found[WAITS], DECIDED: found[DECIDED], FINISHED: found[FINISHED]}
    return json.dumps(data, ensure_ascii=False, indent=2)
