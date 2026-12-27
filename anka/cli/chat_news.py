# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""News of finished work for every chat app: Telegram, Slack, Discord and Teams.

One News reads the task store and says what ended or waits since the start, grouped, at most every
five seconds. It sends nothing itself: the app's loop sends what tick() returns, through the outbox,
so a line is never lost to a crash. Quiet hours hold the news until they are over.
"""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

from anka.cli.language import t
from anka.kernel.store import (
    CANCELLED,
    FAILED,
    PAUSE_AFTER,
    PAUSED_LINE,
    QUEUED,
    RUNNING,
    SUCCEEDED,
    TaskStore,
)
from anka.screen.data import ScreenData
from anka.screen.phone import MAX_TASKS_READ, look_payload
from anka.workspace import config_root

NEWS_EVERY = 5.0
NEWS_LINES = 10
TERMINAL_STATES = (SUCCEEDED, FAILED, CANCELLED)


def _tasks_path() -> Path:
    return config_root() / "tasks.db"


def active_tasks(workspace: Path) -> List[object]:
    """The queued and running tasks of the project; [] when the store cannot be read now."""
    path = _tasks_path()
    if not path.is_file():
        return []
    try:
        rows = TaskStore(path).list(workspace, limit=MAX_TASKS_READ)
    except (sqlite3.Error, OSError, ValueError, KeyError):
        return []
    return [row for row in rows if row.status in (QUEUED, RUNNING)]


def quiet_check(workspace: Path, clock: Callable[[], float] = time.time) -> Callable[[], bool]:
    """Whether the quiet hours of the settings are on now. The settings are read once a minute."""
    from anka.cli.config.manager import ConfigManager
    from anka.cli.quiet import is_quiet

    cache: Dict[str, object] = {"at": -1e18, "hours": ""}

    def now_quiet() -> bool:
        if clock() - float(cache["at"]) >= 60.0:
            cache["at"] = clock()
            try:
                cache["hours"] = ConfigManager(workspace).load_config().quiet_hours
            except Exception:  # Settings that cannot be read hold nothing back.
                cache["hours"] = ""
        return is_quiet(str(cache["hours"]), clock())

    return now_quiet


@dataclass
class _Seen:
    # Finished tasks by id: (status, description, test result); and the runs that wait for you.
    tasks: Dict[str, Tuple[str, str, str]] = field(default_factory=dict)
    waiting: Set[str] = field(default_factory=set)
    # The repeated tasks that are paused now, by schedule id.
    paused: Set[str] = field(default_factory=set)
    # The steps of the running plans: (status, step text), by run and step.
    steps: Dict[str, Tuple[str, str]] = field(default_factory=dict)


class News:
    """Tells the paired account what ended or waits since the start, grouped, at most every 5 s."""

    def __init__(
        self,
        workspace: Path,
        clock: Callable[[], float] = time.monotonic,
        steps: Callable[[], bool] = lambda: False,
        quiet: Callable[[], bool] = lambda: False,
    ) -> None:
        self.workspace = workspace
        self._clock = clock
        self._steps = steps  # Whether each step is told: read at each look, so a yes takes at once.
        self._quiet = quiet  # True in quiet hours: the lines wait, and go out when they are over.
        self._seen: Optional[_Seen] = None
        self._held: List[str] = []
        self._last = -NEWS_EVERY

    def _snapshot(self) -> _Seen:
        payload = look_payload(ScreenData(self.workspace), self.workspace, _tasks_path())
        seen = _Seen()
        for column in ("done", "failed"):
            for task in payload["queue"]["columns"][column]:
                if task["status"] in TERMINAL_STATES:
                    seen.tasks[task["id"]] = (task["status"], task["description"], task["test"])
        if _tasks_path().is_file():  # Looking makes no store: a project without tasks has none.
            seen.paused = set(TaskStore(_tasks_path()).paused_schedules(self.workspace))
        for run in payload["runs"]:
            if isinstance(run.get("waiting"), dict) and run["waiting"].get("text"):
                seen.waiting.add(run["waiting"]["text"])
            for step in run.get("plan") or []:
                key = f"{run.get('title', '')}\n{step.get('step', '')}"
                seen.steps[key] = (step.get("status", ""), step.get("step", ""))
        return seen

    def _lines(self, now: _Seen, before: _Seen) -> List[str]:
        lines = []
        for key, (status, name, tests) in now.tasks.items():
            if key in before.tasks:
                continue
            if status == SUCCEEDED:
                verdict = {"passed": t("tests passed"), "failed": t("tests failed")}.get(
                    tests, t("no test ran")
                )
                lines.append(t("Finished: {task}. {verdict}.", task=name, verdict=verdict))
            elif status == FAILED:
                lines.append(t("Failed: {task}.", task=name))
            else:
                lines.append(t("Stopped: {task}.", task=name))
        for text in sorted(now.waiting - before.waiting):
            lines.append(t("Waits for you: {text}", text=text))
        for schedule in sorted(now.paused - before.paused):  # Once, as the console says it.
            lines.append(t(PAUSED_LINE, id=schedule, count=PAUSE_AFTER))
        for key, (status, text) in now.steps.items():
            # Each step, when it starts and when it is done, if the owner wants it.
            if not self._steps():
                break
            was = before.steps.get(key, ("", ""))[0]
            if status == was or not text:
                continue
            if status == "in_progress":
                lines.append(t("Step started: {step}", step=text))
            elif status == "done":
                lines.append(t("Step done: {step}", step=text))
        return lines

    def tick(self) -> Optional[str]:
        """The grouped news for one message, or None. The first call only takes the start."""
        try:
            now = self._snapshot()
        except Exception:  # A busy or damaged store; the next look may work.
            return None
        if self._seen is None:
            self._seen = now
            return None
        self._held += self._lines(now, self._seen)
        self._seen = now
        if not self._held or self._quiet() or self._clock() - self._last < NEWS_EVERY:
            return None
        self._last = self._clock()
        text = "\n".join(self._held[:NEWS_LINES])
        self._held = self._held[NEWS_LINES:]
        return text

    def hold(self, text: str) -> None:
        """A message that could not be sent is kept for the next one."""
        self._held = text.split("\n") + self._held
