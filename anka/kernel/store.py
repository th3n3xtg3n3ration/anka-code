# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Durable task queue shared by the CLI, the worker, and the API."""

from __future__ import annotations

import datetime
import hashlib
import json
import logging
import os
import platform
import sqlite3
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from anka.cli.language import t
from anka.kernel.schedule import next_time
from anka.workspace import config_root

logger = logging.getLogger(__name__)

# A running task whose worker has been silent this long is presumed crashed.
HEARTBEAT_TIMEOUT_SECONDS = 60.0
MAX_ATTEMPTS = 2
# A worker killed on this computer interrupts its task; that is no crash of the task itself.
MAX_INTERRUPTIONS = 20
STOPPED_TOO_OFTEN = "The worker stopped unexpectedly too often"

QUEUED = "queued"
# A repeated task that failed this many times in a row is paused, until its user starts it again.
PAUSE_AFTER = 3
# The one line about a paused repeated task: the console and the chat news both say it.
PAUSED_LINE = (
    "Repeated task {id} failed {count} times in a row and is paused. "
    "Start it again with: anka queue resume {id}"
)
RUNNING = "running"
SUCCEEDED = "succeeded"
FAILED = "failed"
CANCELLED = "cancelled"
# Parked: an unattended run met an action only the user may allow, and waits for an answer.
WAITING = "waiting"
GRANT_SECONDS = 24 * 60 * 60
# Held by the user: waits in the queue until resumed; its files are not touched.
PAUSED = "paused"

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    workspace TEXT NOT NULL,
    description TEXT NOT NULL,
    budget_usd REAL NOT NULL,
    approval_mode TEXT NOT NULL,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    idempotency_key TEXT,
    owner TEXT,
    heartbeat_at REAL,
    created_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    error TEXT,
    result TEXT,
    interrupted INTEGER NOT NULL DEFAULT 0,
    pause_requested INTEGER NOT NULL DEFAULT 0,
    UNIQUE (workspace, idempotency_key)
);
CREATE TABLE IF NOT EXISTS schedules (
    id TEXT PRIMARY KEY,
    workspace TEXT NOT NULL,
    description TEXT NOT NULL,
    budget_usd REAL NOT NULL,
    rule TEXT NOT NULL,
    next_at REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS grants (
    task_id TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    expires_at REAL NOT NULL,
    used INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (task_id, fingerprint)
);
CREATE INDEX IF NOT EXISTS tasks_by_status ON tasks (workspace, status, sequence);
"""


def _computer() -> str:
    """This computer or container: with a shared Anka folder, a pid means something else there."""
    return hashlib.sha256(platform.node().encode("utf-8")).hexdigest()[:8]


def owner_name(pid: int) -> str:
    """A name for the worker with this pid, which no other worker has."""
    return f"{pid}-{_computer()}-{uuid.uuid4().hex[:8]}"


def worker_alive_here(owner: Optional[str]) -> bool:
    """True only while the worker with this owner name runs on this computer. A pid that is gone,
    or a name from another computer, says nothing that a task could wait for."""
    parts = (owner or "").split("-")
    if len(parts) != 3 or not parts[0].isdigit() or parts[1] != _computer():
        return False
    return not _owner_gone(owner)


def _owner_gone(owner: Optional[str]) -> bool:
    """True when the worker that holds a task has exited on this computer.

    The owner comes from owner_name(). Checking a pid never stops the process; any doubt counts
    as alive, and then the heartbeat decides as before.
    """
    parts = (owner or "").split("-")
    if len(parts) != 3 or not parts[0].isdigit() or parts[1] != _computer():
        return False
    pid = int(parts[0])
    if os.name == "nt":
        return _windows_process_gone(pid)
    try:
        os.kill(pid, 0)  # Sends nothing; POSIX only, since Windows reads 0 as a Ctrl+C.
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


def _windows_process_gone(pid: int) -> bool:
    import ctypes
    from ctypes import wintypes

    still_active, no_such_pid = 259, 87
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.get_last_error() == no_such_pid  # Access denied means it is still there.
    try:
        code = wintypes.DWORD()
        if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value != still_active
    finally:
        kernel.CloseHandle(handle)


@dataclass
class TaskRecord:
    """One persisted task."""

    id: str
    workspace: str
    description: str
    budget_usd: float
    approval_mode: str
    status: str
    attempts: int
    cancel_requested: bool
    created_at: float
    started_at: Optional[float]
    finished_at: Optional[float]
    error: Optional[str]
    result: Dict[str, Any]
    # Whether a schedule queued it.
    repeated: bool = False
    # A command that must succeed before the task counts as done; empty when none.
    until: str = ""
    # When every free model rests, the time (seconds since 1970) the task waits for; else None.
    wait_until: Optional[float] = None
    # How many times a dead worker left this task running.
    interrupted: int = 0
    # A running task that the user asked to pause and that has not stopped yet.
    pause_requested: bool = False
    # What a waiting task needs the user to allow: {"kind", "text", "folder"}; else None.
    question: Optional[Dict[str, Any]] = None
    # The task this one waits for: it starts only once that one has succeeded.
    after: str = ""


def _skipped(text: Any) -> List[str]:
    return [day for day in str(text or "").split(",") if day]


def _schedule(row: sqlite3.Row) -> "Schedule":
    return Schedule(
        row["id"],
        row["description"],
        row["budget_usd"],
        row["rule"],
        row["next_at"],
        bool(row["paused"]),
        tuple(_skipped(row["skip"])),
    )


@dataclass
class Schedule:
    """A task that is queued again and again."""

    id: str
    description: str
    budget_usd: float
    rule: str
    next_at: float
    # Paused after this many failed tasks in a row, until the user resumes it.
    paused: bool = False
    # Dates (YYYY-MM-DD) on which nothing is queued.
    skip: Tuple[str, ...] = ()


class TaskStore:
    """SQLite-backed queue; every method is one transaction."""

    # Set by open_read_only: such an instance never creates, repairs or writes the file.
    _readonly = False

    @classmethod
    def open_read_only(cls, path: Path) -> "TaskStore":
        """A view of an existing queue for `anka screen`: nothing is created, repaired or claimed."""
        store = cls.__new__(cls)
        store.path = path
        store._readonly = True
        return store

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or config_root() / "tasks.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Created here so that task text is never world-readable, even briefly.
        try:
            self._create()
        except sqlite3.OperationalError:
            raise  # Such as a full disk; the file itself may be fine.
        except sqlite3.DatabaseError as exc:
            # Without a queue the console would not even start. Nothing is thrown away.
            aside = self.path.with_name(f"{self.path.name}.damaged-{time.time_ns()}")
            for ending in ("", "-wal", "-shm"):
                file = Path(f"{self.path}{ending}")
                if file.exists():
                    file.rename(f"{aside}{ending}")
            logger.warning("The task queue was damaged (%s) and is now %s", exc, aside)
            self._create()

    def _create(self) -> None:
        os.close(os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600))
        connection = self._connect()
        try:
            connection.executescript(SCHEMA)
            self._add_missing_columns(connection)
        finally:
            connection.close()

    @staticmethod
    def _add_missing_columns(connection: sqlite3.Connection) -> None:
        """Give databases made by older versions the columns added since; old rows keep the default."""
        added = {
            "schedules": {
                "paused": "INTEGER NOT NULL DEFAULT 0",
                "skip": "TEXT NOT NULL DEFAULT ''",
                "notice": "TEXT NOT NULL DEFAULT ''",
            },
            "tasks": {
                "until_command": "TEXT",
                "interrupted": "INTEGER NOT NULL DEFAULT 0",
                "wait_until": "REAL",
                "pause_requested": "INTEGER NOT NULL DEFAULT 0",
                "question": "TEXT",
                "after_id": "TEXT",
                "answered_by": "TEXT",
            },
        }
        for table, columns in added.items():
            there = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
            for name, kind in columns.items():
                if name in there:
                    continue
                try:
                    connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
                except sqlite3.OperationalError as exc:
                    if "duplicate column" not in str(exc):  # Another process added it first.
                        raise

    def set_wait(self, task_id: str, owner: str, until: Optional[float]) -> None:
        """Note until when a running task waits for free requests; None once it goes on."""
        with self._transaction() as db:
            db.execute(
                "UPDATE tasks SET wait_until = ? WHERE id = ? AND owner = ? AND status = ?",
                (until, task_id, owner, RUNNING),
            )

    def submit(
        self,
        workspace: Path,
        description: str,
        budget_usd: float = 5.0,
        approval_mode: str = "Autonomous",
        idempotency_key: Optional[str] = None,
        until: str = "",
        after: str = "",
    ) -> TaskRecord:
        """Queue a task; repeating an idempotency key returns the original task.

        ``after`` names a task of this project that the new one waits for; it must not have failed
        or been cancelled, since then the new one could never start.
        """
        if not description.strip():
            raise ValueError(t("Task description must not be empty"))
        if budget_usd <= 0:
            raise ValueError(t("Budget must be greater than zero"))
        root = str(workspace.resolve())
        with self._transaction() as db:
            if after:
                before = db.execute(
                    "SELECT status FROM tasks WHERE id = ? AND workspace = ?", (after, root)
                ).fetchone()
                if before is None:
                    raise ValueError(t("No task {id} in this project", id=after))
                if before["status"] in (FAILED, CANCELLED):
                    raise ValueError(
                        t("Task {id} did not succeed, so nothing can wait for it", id=after)
                    )
            if idempotency_key:
                row = db.execute(
                    "SELECT * FROM tasks WHERE workspace = ? AND idempotency_key = ?",
                    (root, idempotency_key),
                ).fetchone()
                if row:
                    return self._record(row)
            task_id = f"task-{uuid.uuid4().hex[:10]}"
            db.execute(
                "INSERT INTO tasks (id, workspace, description, budget_usd, approval_mode,"
                " status, idempotency_key, created_at, until_command, after_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    task_id,
                    root,
                    description.strip(),
                    budget_usd,
                    approval_mode,
                    QUEUED,
                    idempotency_key,
                    time.time(),
                    until.strip() or None,
                    after or None,
                ),
            )
            return self._fetch(db, task_id)

    def repeat(
        self, workspace: Path, description: str, rule: str, budget_usd: float = 5.0
    ) -> Schedule:
        """Queue a task whenever its rule says so, while a worker is running."""
        if not description.strip():
            raise ValueError(t("Task description must not be empty"))
        if budget_usd <= 0:
            raise ValueError(t("Budget must be greater than zero"))
        now = time.time()
        schedule = Schedule(
            f"every-{uuid.uuid4().hex[:8]}",
            description.strip(),
            budget_usd,
            " ".join(rule.lower().split()),
            next_time(rule, now),
        )
        with self._transaction() as db:
            db.execute(
                "INSERT INTO schedules (id, workspace, description, budget_usd, rule, next_at,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    schedule.id,
                    str(workspace.resolve()),
                    schedule.description,
                    schedule.budget_usd,
                    schedule.rule,
                    schedule.next_at,
                    now,
                ),
            )
        return schedule

    def schedules(self, workspace: Path) -> List[Schedule]:
        with self._transaction() as db:
            rows = db.execute(
                "SELECT * FROM schedules WHERE workspace = ? ORDER BY next_at",
                (str(workspace.resolve()),),
            ).fetchall()
        return [_schedule(row) for row in rows]

    def skip_dates(self, schedule_id: str, dates: Sequence[str]) -> Schedule:
        """Nothing is queued on these dates (YYYY-MM-DD); the rule goes on as before."""
        clean = set()
        for text in dates:
            try:
                clean.add(datetime.date.fromisoformat(text.strip()).isoformat())
            except ValueError as exc:
                raise ValueError(t("Write a date as 2026-12-31: {text}", text=text)) from exc
        with self._transaction() as db:
            row = db.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
            if row is None:
                raise KeyError(schedule_id)
            merged = sorted(set(_skipped(row["skip"])) | clean)
            db.execute(
                "UPDATE schedules SET skip = ? WHERE id = ?", (",".join(merged), schedule_id)
            )
            return _schedule(
                db.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
            )

    def paused_schedules(self, workspace: Path) -> List[str]:
        """The ids of this project's repeated tasks that are paused now; read, not taken."""
        with self._transaction() as db:
            rows = db.execute(
                "SELECT id FROM schedules WHERE workspace = ? AND paused = 1",
                (str(workspace.resolve()),),
            ).fetchall()
        return [row["id"] for row in rows]

    def take_notices(self, workspace: Path) -> List[str]:
        """The notices of repeated tasks paused since the last time; each is given once."""
        with self._transaction() as db:
            rows = db.execute(
                "SELECT id, notice FROM schedules WHERE workspace = ? AND notice != ''",
                (str(workspace.resolve()),),
            ).fetchall()
            for row in rows:
                db.execute("UPDATE schedules SET notice = '' WHERE id = ?", (row["id"],))
        return [row["notice"] for row in rows]

    def resume_schedule(self, schedule_id: str) -> bool:
        """Start a schedule again, paused or not; False when there is no such schedule."""
        with self._transaction() as db:
            if (
                db.execute("SELECT 1 FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
                is None
            ):
                return False
            db.execute("UPDATE schedules SET paused = 0 WHERE id = ?", (schedule_id,))
            return True

    def pause_failing(self, task_id: str) -> Optional[str]:
        """Pause the schedule of a task that failed, once it failed PAUSE_AFTER times in a row.

        Returns the one line to tell the user when the schedule was paused just now, else None.
        """
        with self._transaction() as db:
            task = db.execute(
                "SELECT workspace, idempotency_key FROM tasks WHERE id = ?", (task_id,)
            ).fetchone()
            if task is None or not task["idempotency_key"] or ":" not in task["idempotency_key"]:
                return None
            schedule_id = task["idempotency_key"].split(":", 1)[0]
            recent = db.execute(
                "SELECT status FROM tasks WHERE workspace = ? AND idempotency_key LIKE ?"
                " ORDER BY created_at DESC LIMIT ?",
                (task["workspace"], f"{schedule_id}:%", PAUSE_AFTER),
            ).fetchall()
            if len(recent) < PAUSE_AFTER or any(row["status"] != FAILED for row in recent):
                return None
            message = t(PAUSED_LINE, id=schedule_id, count=PAUSE_AFTER)
            done = db.execute(
                "UPDATE schedules SET paused = 1, notice = ? WHERE id = ? AND paused = 0",
                (message, schedule_id),
            )
            if done.rowcount == 0:
                return None
            return message

    def stop_repeating(self, schedule_id: str) -> bool:
        with self._transaction() as db:
            done = db.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
            return done.rowcount > 0

    def queue_due(self, workspace: Path) -> None:
        """Queue what is due: once, however often it was missed, and never on top of itself."""
        root, now = str(workspace.resolve()), time.time()
        with self._transaction() as db:
            due = db.execute(
                "SELECT * FROM schedules WHERE workspace = ? AND next_at <= ?", (root, now)
            ).fetchall()
            today = datetime.date.fromtimestamp(now).isoformat()
            for row in due:
                db.execute(
                    "UPDATE schedules SET next_at = ? WHERE id = ?",
                    (next_time(row["rule"], now), row["id"]),
                )
                if row["paused"] or today in _skipped(row["skip"]):
                    continue  # The time goes on; nothing is queued now.
                db.execute(
                    "INSERT INTO tasks (id, workspace, description, budget_usd, approval_mode,"
                    " status, idempotency_key, created_at) SELECT ?, ?, ?, ?, ?, ?, ?, ?"
                    " WHERE NOT EXISTS (SELECT 1 FROM tasks WHERE workspace = ?"
                    " AND status IN (?, ?) AND idempotency_key LIKE ?)",
                    (
                        f"task-{uuid.uuid4().hex[:10]}",
                        root,
                        row["description"],
                        row["budget_usd"],
                        "Autonomous",
                        QUEUED,
                        f"{row['id']}:{now}",
                        now,
                        root,
                        QUEUED,
                        RUNNING,
                        f"{row['id']}:%",
                    ),
                )

    def claim_next(self, workspace: Path, owner: str) -> Optional[TaskRecord]:
        """Take the oldest queued task unless another worker is busy in this workspace."""
        root = str(workspace.resolve())
        now = time.time()
        with self._transaction() as db:
            self._recover_abandoned(db, root, now)
            row = db.execute(
                "SELECT id FROM tasks WHERE workspace = ? AND status = ? AND NOT EXISTS"
                " (SELECT 1 FROM tasks WHERE workspace = ? AND status = ? AND owner != ?)"
                " AND (after_id IS NULL OR after_id IN (SELECT id FROM tasks WHERE status = ?))"
                " ORDER BY sequence LIMIT 1",
                (root, QUEUED, root, RUNNING, owner, SUCCEEDED),
            ).fetchone()
            if row is None:
                return None
            db.execute(
                "UPDATE tasks SET status = ?, owner = ?, heartbeat_at = ?, started_at = ?,"
                " attempts = attempts + 1 WHERE id = ?",
                (RUNNING, owner, now, now, row["id"]),
            )
            return self._fetch(db, row["id"])

    def recover(self, workspace: Path) -> None:
        """Give back the tasks whose worker died here, as claim_next does; a console asks before it waits."""
        with self._transaction() as db:
            self._recover_abandoned(db, str(workspace.resolve()), time.time())

    def claim_task(self, task_id: str, owner: str) -> Optional[TaskRecord]:
        """Take one queued task by its id, unless another worker is busy in its workspace."""
        now = time.time()
        with self._transaction() as db:
            row = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if row is not None:
                self._recover_abandoned(db, row["workspace"], now)
                row = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if row is None or row["status"] != QUEUED:
                return None
            if row["after_id"]:
                before = db.execute(
                    "SELECT status FROM tasks WHERE id = ?", (row["after_id"],)
                ).fetchone()
                if before is None or before["status"] != SUCCEEDED:
                    return None  # It waits until the task before it has succeeded.
            busy = db.execute(
                "SELECT 1 FROM tasks WHERE workspace = ? AND status = ? AND owner != ?",
                (row["workspace"], RUNNING, owner),
            ).fetchone()
            if busy is not None:
                return None
            db.execute(
                "UPDATE tasks SET status = ?, owner = ?, heartbeat_at = ?, started_at = ?,"
                " attempts = attempts + 1 WHERE id = ?",
                (RUNNING, owner, now, now, task_id),
            )
            return self._fetch(db, task_id)

    def heartbeat(self, task_id: str, owner: str) -> bool:
        """Report progress; return False once the task should stop."""
        with self._transaction() as db:
            db.execute(
                "UPDATE tasks SET heartbeat_at = ? WHERE id = ? AND owner = ? AND status = ?",
                (time.time(), task_id, owner, RUNNING),
            )
            row = db.execute(
                "SELECT 1 FROM tasks WHERE id = ? AND owner = ? AND status = ?"
                " AND cancel_requested = 0 AND pause_requested = 0",
                (task_id, owner, RUNNING),
            ).fetchone()
            return row is not None

    def finish(
        self,
        task_id: str,
        owner: str,
        status: str,
        error: Optional[str] = None,
        result: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Record a final state, unless another worker has since taken the task over."""
        with self._transaction() as db:
            done = db.execute(
                "UPDATE tasks SET status = ?, error = ?, result = ?, finished_at = ?"
                " WHERE id = ? AND owner = ? AND status = ?",
                (status, error, json.dumps(result or {}), time.time(), task_id, owner, RUNNING),
            )
            if done.rowcount and status in (FAILED, CANCELLED):
                self._drop_waiting(db, task_id)

    def release(self, task_id: str, owner: str) -> None:
        """Return an interrupted task to the queue without counting the attempt."""
        with self._transaction() as db:
            db.execute(
                "UPDATE tasks SET status = ?, owner = NULL, attempts = attempts - 1"
                " WHERE id = ? AND owner = ? AND status = ?",
                (QUEUED, task_id, owner, RUNNING),
            )

    def pause(self, task_id: str) -> TaskRecord:
        """Hold a queued task, or ask a running one to stop; a running one waits as paused."""
        with self._transaction() as db:
            self._fetch(db, task_id)
            db.execute(
                "UPDATE tasks SET status = ? WHERE id = ? AND status = ?",
                (PAUSED, task_id, QUEUED),
            )
            db.execute(
                "UPDATE tasks SET pause_requested = 1 WHERE id = ? AND status = ?",
                (task_id, RUNNING),
            )
            return self._fetch(db, task_id)

    def resume(self, task_id: str) -> TaskRecord:
        """Put a paused task back in the queue; a pause not yet taken effect is withdrawn."""
        with self._transaction() as db:
            self._fetch(db, task_id)
            db.execute(
                "UPDATE tasks SET status = ?, pause_requested = 0 WHERE id = ? AND status = ?",
                (QUEUED, task_id, PAUSED),
            )
            db.execute(
                "UPDATE tasks SET pause_requested = 0 WHERE id = ? AND status = ?",
                (task_id, RUNNING),
            )
            return self._fetch(db, task_id)

    def park(self, task_id: str, owner: str) -> bool:
        """Hold a running task that was asked to pause; its attempt does not count."""
        with self._transaction() as db:
            cursor = db.execute(
                "UPDATE tasks SET status = ?, owner = NULL, attempts = attempts - 1,"
                " pause_requested = 0 WHERE id = ? AND owner = ? AND status = ?"
                " AND pause_requested = 1 AND cancel_requested = 0",
                (PAUSED, task_id, owner, RUNNING),
            )
            return cursor.rowcount == 1

    def park_for_you(self, task_id: str, owner: str, question: Dict[str, Any]) -> bool:
        """A running task stops and waits for the user's answer to ``question``."""
        with self._transaction() as db:
            cursor = db.execute(
                "UPDATE tasks SET status = ?, owner = NULL, attempts = attempts - 1,"
                " question = ? WHERE id = ? AND owner = ? AND status = ?",
                (WAITING, json.dumps(question, ensure_ascii=False), task_id, owner, RUNNING),
            )
            return cursor.rowcount == 1

    def answer(
        self,
        task_id: str,
        allow: bool,
        now: Optional[float] = None,
        origin: str = "console",
        grant_seconds: float = GRANT_SECONDS,
    ) -> TaskRecord:
        """The user's answer to a waiting task: a yes grants that one action and queues the task
        again; a no cancels it.

        The answer comes from the user's console or command line (origin "console"), or from a
        paired chat app (origin "chat") when the user has switched that on for the app. A chat
        answer is only for the owner's private chat, only for the actions that
        anka/cli/chat_approvals.py allows, and its grant lasts only ``grant_seconds``. The origin
        is kept with the task (tasks.answered_by), so the record shows where each answer came from.
        Nothing else may answer a task."""
        from anka.execution.parking import fingerprint

        moment = time.time() if now is None else now
        with self._transaction() as db:
            row = self._fetch(db, task_id)
            if row.status != WAITING or row.question is None:
                raise ValueError(t("This task does not wait for an answer"))
            db.execute("UPDATE tasks SET answered_by = ? WHERE id = ?", (origin, task_id))
            if allow:
                db.execute(
                    "INSERT OR REPLACE INTO grants (task_id, fingerprint, expires_at, used)"
                    " VALUES (?, ?, ?, 0)",
                    (task_id, fingerprint(row.question), moment + grant_seconds),
                )
                db.execute(
                    "UPDATE tasks SET status = ?, question = NULL WHERE id = ? AND status = ?",
                    (QUEUED, task_id, WAITING),
                )
            else:
                db.execute(
                    "UPDATE tasks SET status = ?, question = NULL, finished_at = ?, error = ?"
                    " WHERE id = ? AND status = ?",
                    (CANCELLED, moment, "Refused by you", task_id, WAITING),
                )
            return self._fetch(db, task_id)

    def use_grant(self, task_id: str, fingerprint_text: str, now: Optional[float] = None) -> bool:
        """Spend the grant for one exact action, once, if it is still in its day."""
        moment = time.time() if now is None else now
        with self._transaction() as db:
            cursor = db.execute(
                "UPDATE grants SET used = 1 WHERE task_id = ? AND fingerprint = ?"
                " AND used = 0 AND expires_at > ?",
                (task_id, fingerprint_text, moment),
            )
            return cursor.rowcount == 1

    def cancel(self, task_id: str) -> TaskRecord:
        """Cancel a queued, paused or waiting task now, or ask the worker to stop a running one."""
        with self._transaction() as db:
            self._fetch(db, task_id)
            db.execute("DELETE FROM grants WHERE task_id = ?", (task_id,))
            stopped = db.execute(
                "UPDATE tasks SET status = ?, finished_at = ?, question = NULL"
                " WHERE id = ? AND status IN (?, ?, ?)",
                (CANCELLED, time.time(), task_id, QUEUED, PAUSED, WAITING),
            )
            db.execute(
                "UPDATE tasks SET cancel_requested = 1 WHERE id = ? AND status = ?",
                (task_id, RUNNING),
            )
            if stopped.rowcount:
                self._drop_waiting(db, task_id)
            return self._fetch(db, task_id)

    @staticmethod
    def _drop_waiting(db: sqlite3.Connection, task_id: str) -> None:
        """Tasks that waited for this one cannot start now: they are cancelled, with the reason."""
        db.execute(
            "UPDATE tasks SET status = ?, finished_at = ?, error = ?"
            " WHERE after_id = ? AND status IN (?, ?)",
            (
                CANCELLED,
                time.time(),
                t("Cancelled: the task it waited for did not succeed"),
                task_id,
                QUEUED,
                WAITING,
            ),
        )

    def get(self, task_id: str) -> TaskRecord:
        """Return one task or raise KeyError."""
        with self._transaction() as db:
            return self._fetch(db, task_id)

    def list(self, workspace: Path, limit: int = 50) -> List[TaskRecord]:
        """Return the newest tasks of one workspace, oldest first."""
        with self._transaction() as db:
            rows = db.execute(
                "SELECT * FROM tasks WHERE workspace = ? ORDER BY sequence DESC LIMIT ?",
                (str(workspace.resolve()), limit),
            ).fetchall()
        return [self._record(row) for row in reversed(rows)]

    def recent(self, since: float, limit: int = 200) -> List[TaskRecord]:
        """Return the tasks of every project that wait or ended at or after ``since``, newest first."""
        with self._transaction() as db:
            rows = db.execute(
                "SELECT * FROM tasks WHERE status = ? OR finished_at >= ?"
                " ORDER BY sequence DESC LIMIT ?",
                (QUEUED, since, limit),
            ).fetchall()
        return [self._record(row) for row in rows]

    def counts(self, workspace: Path) -> Dict[str, int]:
        """Return the number of tasks in each state."""
        with self._transaction() as db:
            rows = db.execute(
                "SELECT status, COUNT(*) AS total FROM tasks WHERE workspace = ? GROUP BY status",
                (str(workspace.resolve()),),
            ).fetchall()
        return {row["status"]: row["total"] for row in rows}

    @staticmethod
    def _recover_abandoned(db: sqlite3.Connection, root: str, now: float) -> None:
        killed = db.execute(
            "SELECT id, owner, cancel_requested, interrupted FROM tasks"
            " WHERE workspace = ? AND status = ?",
            (root, RUNNING),
        ).fetchall()
        for row in killed:
            if not _owner_gone(row["owner"]):
                continue
            if row["cancel_requested"]:
                db.execute(
                    "UPDATE tasks SET status = ?, finished_at = ? WHERE id = ?",
                    (CANCELLED, now, row["id"]),
                )
            elif row["interrupted"] + 1 >= MAX_INTERRUPTIONS:
                db.execute(
                    "UPDATE tasks SET status = ?, finished_at = ?, error = ? WHERE id = ?",
                    (FAILED, now, t(STOPPED_TOO_OFTEN), row["id"]),
                )
            else:
                # Interrupted, not tried: the attempt does not count, as with release().
                db.execute(
                    "UPDATE tasks SET status = ?, owner = NULL, attempts = attempts - 1,"
                    " wait_until = NULL, interrupted = interrupted + 1 WHERE id = ?",
                    (QUEUED, row["id"]),
                )
        abandoned = (root, RUNNING, now - HEARTBEAT_TIMEOUT_SECONDS)
        where = " WHERE workspace = ? AND status = ? AND heartbeat_at < ?"
        db.execute(
            "UPDATE tasks SET status = ?, finished_at = ?" + where + " AND cancel_requested = 1",
            (CANCELLED, now, *abandoned),
        )
        db.execute(
            "UPDATE tasks SET status = ?, finished_at = ?, error = ?"
            + where
            + " AND attempts >= ?",
            (FAILED, now, "The worker stopped unexpectedly", *abandoned, MAX_ATTEMPTS),
        )
        # It may have stopped in the middle of applying, so what it wrote is taken back first.
        db.execute(
            "UPDATE tasks SET status = ?, owner = NULL, wait_until = NULL,"
            " interrupted = interrupted + 1" + where,
            (QUEUED, *abandoned),
        )

    def _connect(self) -> sqlite3.Connection:
        if self._readonly:
            uri = f"{self.path.resolve().as_uri()}?mode=ro"
            connection = sqlite3.connect(uri, uri=True, timeout=5, isolation_level=None)
            connection.row_factory = sqlite3.Row
            return connection
        connection = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        connection.row_factory = sqlite3.Row
        return connection

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            # A reader takes no write lock, so it never waits for a worker that holds one.
            connection.execute("BEGIN" if self._readonly else "BEGIN IMMEDIATE")
            try:
                yield connection
            except BaseException:
                connection.execute("ROLLBACK")
                raise
            connection.execute("COMMIT")
        finally:
            connection.close()

    def _fetch(self, db: sqlite3.Connection, task_id: str) -> TaskRecord:
        row = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            raise KeyError(task_id)
        return self._record(row)

    @staticmethod
    def _record(row: sqlite3.Row) -> TaskRecord:
        columns = row.keys()
        return TaskRecord(
            id=row["id"],
            workspace=row["workspace"],
            description=row["description"],
            budget_usd=row["budget_usd"],
            approval_mode=row["approval_mode"],
            status=row["status"],
            attempts=row["attempts"],
            cancel_requested=bool(row["cancel_requested"]),
            created_at=row["created_at"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            error=row["error"],
            result=json.loads(row["result"] or "{}"),
            repeated=(row["idempotency_key"] or "").startswith("every-"),
            until=row["until_command"] or "",
            # `anka screen` only reads, also a file made before these columns.
            wait_until=row["wait_until"] if "wait_until" in columns else None,
            interrupted=row["interrupted"] if "interrupted" in columns else 0,
            pause_requested=bool(row["pause_requested"]) if "pause_requested" in columns else False,
            question=json.loads(row["question"])
            if "question" in columns and row["question"]
            else None,
            after=row["after_id"] if "after_id" in columns and row["after_id"] else "",
        )
