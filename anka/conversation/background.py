# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The background sessions one open console runs: the ones its conversation started, one at a time.

The console takes only the tasks its conversation started (talk_tools), through the same worker
and copies as `anka work`; the store's lock keeps a task from being taken twice, and a running
`anka work` in the same project keeps its place, so the console waits. The company rule
`unattended: false` keeps them queued. When the console closes they wait and it says so. Each
outcome is written to this conversation's inbox by the program, from the facts of the run.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Callable, List, Optional

from anka.company import rules as cr
from anka.conversation import inbox, talk_tools
from anka.conversation.session import SessionManager
from anka.execution.worker import TaskWorker
from anka.kernel.store import QUEUED, TaskRecord

MAX_REPORT = 600  # Characters of one outcome line.


def outcome_text(title: str, record: TaskRecord) -> str:
    """The report, written from the facts of the run: status, files, tests, cost, how to take over."""
    result = record.result or {}
    files = list(result.get("files") or [])
    parts = [f"{title}: {record.status}"]
    if files:
        shown = ", ".join(str(item) for item in files[:8])
        more = f" and {len(files) - 8} more" if len(files) > 8 else ""
        parts.append(f"changed {len(files)}: {shown}{more}")
    else:
        parts.append("no files changed")
    if result.get("validation") is not None:
        parts.append(f"tests: {result['validation']}")
    if result.get("cost_usd") is not None:
        parts.append(f"cost ${float(result['cost_usd']):.4f}")
    if record.error:
        parts.append(f"error: {str(record.error)[:160]}")
    if result.get("kept"):
        parts.append(
            "the changes are kept as the project's last task: the next request here continues them"
        )
    elif result.get("status") == "applied":
        parts.append("the changes are in the project already (see git diff)")
    else:
        parts.append(f"not applied: take the changes over with /queue show {record.id}")
    return "; ".join(parts)[:MAX_REPORT]


class Background:
    """Runs the queued sessions of one conversation while its console is open."""

    def __init__(
        self,
        manager: SessionManager,
        own: str,
        workspace: Path,
        store: Any,
        on_line: Optional[Callable[[str, TaskRecord], None]] = None,
        executor_factory: Optional[Callable[[], Any]] = None,
        parallel: int = 1,
    ) -> None:
        self.manager = manager
        self.own = own
        self.workspace = workspace
        self.store = store
        self.on_line = on_line  # Shows one quiet line per outcome: (name, record).
        self.executor_factory = executor_factory  # None: the same executor as `anka work`.
        self.parallel = max(1, parallel)  # Sessions run at the same time; the settings cap it.
        self._worker: Optional[TaskWorker] = None
        self._task: Optional[asyncio.Future] = None

    def waiting(self) -> List[str]:
        """Sessions this conversation started that are still queued, oldest first."""
        out = []
        self.store.recover(self.workspace)  # A session whose console was killed waits here again.
        for task_id in talk_tools.started_ids(self.manager, self.own):
            try:
                if self.store.get(task_id).status == QUEUED:
                    out.append(task_id)
            except KeyError:
                continue
        return out

    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def ensure(self) -> str:
        """Start the worker if something waits and it is not running; returns a plain note, or ""."""
        if self.running() or not self.waiting():
            return ""
        if not cr.unattended_allowed():
            return "The sessions wait: the company rules do not allow unattended runs."
        self._worker = TaskWorker(
            self.store,
            self.workspace,
            executor_factory=self.executor_factory,
            on_finished=self._finished,
            only=self.waiting,
            parallel=self.parallel,
        )
        self._task = asyncio.ensure_future(self._worker.run(watch=True))
        return ""

    def _finished(self, record: TaskRecord) -> None:
        titles = talk_tools.started_titles(self.manager, self.own)
        title = titles.get(record.id, record.id)
        try:
            inbox.report_own(self.manager, self.own, outcome_text(title, record))
        except (inbox.InboxError, OSError):
            pass  # A full inbox keeps the report out; the console line below still shows it.
        if self.on_line is not None:
            self.on_line(title, record)

    async def close(self) -> int:
        """The console closes: the running session gives its task back; the rest keeps waiting."""
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        self._task = None
        return len(self.waiting())
