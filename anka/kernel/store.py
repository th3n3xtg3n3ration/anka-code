"""Durable task queue shared by the CLI, the worker, and the API."""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from anka.kernel.schedule import next_time
from anka.workspace import config_root

logger = logging.getLogger(__name__)

# A running task whose worker has been silent this long is presumed crashed.
HEARTBEAT_TIMEOUT_SECONDS = 60.0
MAX_ATTEMPTS = 2

QUEUED = "queued"
RUNNING = "running"
SUCCEEDED = "succeeded"
FAILED = "failed"
CANCELLED = "cancelled"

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
CREATE INDEX IF NOT EXISTS tasks_by_status ON tasks (workspace, status, sequence);
"""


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


@dataclass
class Schedule:
    """A task that is queued again and again."""

    id: str
    description: str
    budget_usd: float
    rule: str
    next_at: float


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
            self._add_until_column(connection)
            self._add_wait_column(connection)
        finally:
            connection.close()

    @staticmethod
    def _add_until_column(connection: sqlite3.Connection) -> None:
        """Give databases made before --until a column for it; old rows keep NULL."""
        columns = {row[1] for row in connection.execute("PRAGMA table_info(tasks)")}
        if "until_command" in columns:
            return
        try:
            connection.execute("ALTER TABLE tasks ADD COLUMN until_command TEXT")
        except sqlite3.OperationalError as exc:
            if "duplicate column" not in str(exc):  # Another process added it first.
                raise

    @staticmethod
    def _add_wait_column(connection: sqlite3.Connection) -> None:
        """Give databases made before free models a column for the wait; old rows keep NULL."""
        columns = {row[1] for row in connection.execute("PRAGMA table_info(tasks)")}
        if "wait_until" in columns:
            return
        try:
            connection.execute("ALTER TABLE tasks ADD COLUMN wait_until REAL")
        except sqlite3.OperationalError as exc:
            if "duplicate column" not in str(exc):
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
    ) -> TaskRecord:
        """Queue a task; repeating an idempotency key returns the original task."""
        if not description.strip():
            raise ValueError("Task description must not be empty")
        if budget_usd <= 0:
            raise ValueError("Budget must be greater than zero")
        root = str(workspace.resolve())
        with self._transaction() as db:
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
                " status, idempotency_key, created_at, until_command)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
                ),
            )
            return self._fetch(db, task_id)

    def repeat(
        self, workspace: Path, description: str, rule: str, budget_usd: float = 5.0
    ) -> Schedule:
        """Queue a task whenever its rule says so, while a worker is running."""
        if not description.strip():
            raise ValueError("Task description must not be empty")
        if budget_usd <= 0:
            raise ValueError("Budget must be greater than zero")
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
        return [
            Schedule(row["id"], row["description"], row["budget_usd"], row["rule"], row["next_at"])
            for row in rows
        ]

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
            for row in due:
                db.execute(
                    "UPDATE schedules SET next_at = ? WHERE id = ?",
                    (next_time(row["rule"], now), row["id"]),
                )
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
                " ORDER BY sequence LIMIT 1",
                (root, QUEUED, root, RUNNING, owner),
            ).fetchone()
            if row is None:
                return None
            db.execute(
                "UPDATE tasks SET status = ?, owner = ?, heartbeat_at = ?, started_at = ?,"
                " attempts = attempts + 1 WHERE id = ?",
                (RUNNING, owner, now, now, row["id"]),
            )
            return self._fetch(db, row["id"])

    def heartbeat(self, task_id: str, owner: str) -> bool:
        """Report progress; return False once the task should stop."""
        with self._transaction() as db:
            db.execute(
                "UPDATE tasks SET heartbeat_at = ? WHERE id = ? AND owner = ? AND status = ?",
                (time.time(), task_id, owner, RUNNING),
            )
            row = db.execute(
                "SELECT 1 FROM tasks WHERE id = ? AND owner = ? AND status = ?"
                " AND cancel_requested = 0",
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
            db.execute(
                "UPDATE tasks SET status = ?, error = ?, result = ?, finished_at = ?"
                " WHERE id = ? AND owner = ? AND status = ?",
                (status, error, json.dumps(result or {}), time.time(), task_id, owner, RUNNING),
            )

    def release(self, task_id: str, owner: str) -> None:
        """Return an interrupted task to the queue without counting the attempt."""
        with self._transaction() as db:
            db.execute(
                "UPDATE tasks SET status = ?, owner = NULL, attempts = attempts - 1"
                " WHERE id = ? AND owner = ? AND status = ?",
                (QUEUED, task_id, owner, RUNNING),
            )

    def cancel(self, task_id: str) -> TaskRecord:
        """Cancel a queued task now, or ask the worker to stop a running one."""
        with self._transaction() as db:
            self._fetch(db, task_id)
            db.execute(
                "UPDATE tasks SET status = ?, finished_at = ? WHERE id = ? AND status = ?",
                (CANCELLED, time.time(), task_id, QUEUED),
            )
            db.execute(
                "UPDATE tasks SET cancel_requested = 1 WHERE id = ? AND status = ?",
                (task_id, RUNNING),
            )
            return self._fetch(db, task_id)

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
        db.execute("UPDATE tasks SET status = ?, owner = NULL" + where, (QUEUED, *abandoned))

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
            wait_until=row["wait_until"],
        )
