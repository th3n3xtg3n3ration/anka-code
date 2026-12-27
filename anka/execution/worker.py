# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Unattended execution of queued tasks for one workspace."""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from typing import Any, Callable, List, Optional

from anka.company import rules as cr
from anka.company.rules import RulesError, cap_budget
from anka.execution import kept
from anka.execution.autonomous import AutonomousExecutor
from anka.execution.checkpoint import CheckpointStore
from anka.execution.parking import fingerprint
from anka.kernel.store import CANCELLED, FAILED, SUCCEEDED, TaskRecord, TaskStore, owner_name

logger = logging.getLogger(__name__)

HEARTBEAT_SECONDS = 2.0


class TaskWorker:
    """Claim, run, and record tasks, by default one at a time."""

    def __init__(
        self,
        store: TaskStore,
        workspace: Path,
        executor_factory: Optional[Callable[[], Any]] = None,
        max_total_usd: Optional[float] = None,
        on_finished: Optional[Callable[[TaskRecord], None]] = None,
        on_started: Optional[Callable[[TaskRecord, Any], None]] = None,
        parallel: int = 1,
        notifier: Optional[Any] = None,
        park: bool = False,
        only: Optional[Callable[[], List[str]]] = None,
    ) -> None:
        self.store = store
        self.workspace = workspace.resolve()
        self.executor_factory = executor_factory or (
            lambda: AutonomousExecutor(root_path=self.workspace, require_tests=True)
        )
        self.max_total_usd = max_total_usd
        self.on_finished = on_finished
        self.on_started = on_started
        self.parallel = parallel
        self.notifier = notifier  # Told when a task ends; see anka.cli.notify.
        # An action that needs the user parks the task instead of being refused.
        self.park = park
        # Only these tasks, in this order, when given: a console runs the sessions it started.
        self.only = only
        # What running tasks may still spend.
        self.reserved_usd = 0.0
        self.owner = owner_name(os.getpid())
        self.spent_usd = 0.0
        self.completed = 0
        self.failed = 0

    @property
    def budget_left(self) -> Optional[float]:
        if self.max_total_usd is None:
            return None
        return self.max_total_usd - self.spent_usd - self.reserved_usd

    async def run(self, watch: bool = False, poll_seconds: float = 2.0) -> None:
        """Drain the queue; with ``watch``, keep waiting for new tasks."""
        # Copies of tasks that ended or were cancelled while they waited are removed now.
        kept.sweep(self.store)
        workers = [
            asyncio.ensure_future(self._work_through(watch, poll_seconds))
            for _ in range(self.parallel)
        ]
        try:
            await asyncio.gather(*workers)
        finally:
            for worker in workers:
                worker.cancel()
            # Each one still has to give its task back.
            await asyncio.gather(*workers, return_exceptions=True)

    async def _work_through(self, watch: bool, poll_seconds: float) -> None:
        # A company or computer rule that forbids unattended runs: queued tasks stay queued.
        if not cr.unattended_allowed():
            return
        while self.budget_left is None or self.budget_left > 0:
            if self.only is not None:
                task = self._claim_listed()
            else:
                self.store.queue_due(self.workspace)
                task = self.store.claim_next(self.workspace, self.owner)
            if task is not None:
                await self.run_task(task)
            elif watch:
                await asyncio.sleep(poll_seconds)
            else:
                return

    def _claim_listed(self) -> Optional[TaskRecord]:
        """The first listed task this worker can take; the store's lock says who has it."""
        for task_id in self.only():
            task = self.store.claim_task(task_id, self.owner)
            if task is not None:
                return task
        return None

    async def run_task(self, task: TaskRecord) -> TaskRecord:
        """Execute one claimed task and persist its outcome."""
        try:
            # A task queued before a company limit was set may not spend more than that limit now.
            budget = cap_budget(task.budget_usd)
        except RulesError:
            budget = (
                0.0  # A broken rules file: the task spends nothing, and the reason is in the log.
            )
        if self.budget_left is not None:
            budget = min(budget, self.budget_left)
        self.reserved_usd += budget
        try:
            if task.interrupted:
                # A worker died while this task may have been applying: take that back first.
                undone = self._take_back_interrupted(task)
                if undone is not None:
                    self.store.finish(task.id, self.owner, FAILED, undone)
                    self.failed += 1
                    return self.store.get(task.id)
            return await self._run_within(task, budget)
        finally:
            self.reserved_usd -= budget

    def _take_back_interrupted(self, task: TaskRecord) -> Optional[str]:
        """Undo the restore points of an interrupted run; return why that failed, if it did."""
        checkpoints = CheckpointStore(self.workspace)
        try:
            for checkpoint_id in checkpoints.tagged(task.id):
                checkpoints.undo(checkpoint_id)
        except (OSError, RuntimeError, ValueError) as exc:
            return str(exc)
        return None

    async def _run_within(self, task: TaskRecord, budget: float) -> TaskRecord:
        executor = self.executor_factory()
        executor.nothing_is_fine = task.repeated
        executor.until = task.until  # Set by the user's own command line, when queued.
        executor.on_free_wait = lambda until: self.store.set_wait(task.id, self.owner, until)
        executor.task_id = task.id
        executor.park_unattended = self.park
        # The copy stays while the task waits; it is removed when the task ends (see _record).
        executor.keep_copy = True
        executor.grant = lambda refusal: self.store.use_grant(task.id, fingerprint(refusal))
        if self.on_started is not None:
            self.on_started(task, executor)
        execution = asyncio.ensure_future(
            executor.execute_autonomous_task(
                task.description,
                approval_mode=task.approval_mode,
                max_budget_usd=budget,
            )
        )
        stopped = False
        try:
            while not execution.done():
                await asyncio.wait({execution}, timeout=HEARTBEAT_SECONDS)
                if not execution.done() and not self.store.heartbeat(task.id, self.owner):
                    stopped = True
                    execution.cancel()
                    await asyncio.gather(execution, return_exceptions=True)
        except asyncio.CancelledError:
            # The worker itself is shutting down; leave the task for the next one.
            execution.cancel()
            await asyncio.gather(execution, return_exceptions=True)
            if self._applied(executor):
                self._record(task, executor, SUCCEEDED, None)
            else:
                self.store.release(task.id, self.owner)
            raise

        error: Optional[str] = None
        parked = getattr(executor, "parked", None)
        if parked and not self._applied(executor):
            if self.store.park_for_you(task.id, self.owner, parked):
                self.spent_usd += self._spent(executor)
                if self.notifier is not None:
                    self.notifier.task_waiting(self.store.get(task.id))
                return self.store.get(task.id)
        if stopped and not self._applied(executor) and self.store.park(task.id, self.owner):
            # Paused by the user: nothing was written, so the task waits and runs again on resume.
            self.spent_usd += self._spent(executor)
            return self.store.get(task.id)
        if self._applied(executor):
            status = SUCCEEDED
        elif stopped or execution.cancelled():
            status, error = CANCELLED, "Cancelled while running"
        elif execution.exception() is not None:
            status, error = FAILED, str(execution.exception())
        elif execution.result():
            status = SUCCEEDED
        else:
            status = FAILED
            error = getattr(self._outcome(executor), "error", None) or "Task failed"
        return self._record(task, executor, status, error)

    def _record(
        self, task: TaskRecord, executor: Any, status: str, error: Optional[str]
    ) -> TaskRecord:
        outcome = self._outcome(executor)
        result = outcome.to_dict() if outcome is not None else {}
        # First: the copy's changes are kept, and their names known, for the record.
        self._let_go(task.id, executor)
        kept_paths = getattr(executor, "kept_paths", None)
        if kept_paths and not result.get("files") and status != SUCCEEDED:
            # Stopped or failed after writing: the changes are kept as the project's last task.
            result["files"] = list(kept_paths)
            result["kept"] = True
        self.spent_usd += float(result.get("cost_usd", 0.0))
        self.completed += status == SUCCEEDED
        self.failed += status == FAILED
        self.store.finish(task.id, self.owner, status, error, result)
        if status == FAILED:
            paused = self.store.pause_failing(
                task.id
            )  # The one notice, when it has just been paused.
            if paused:
                logger.warning(paused)
                if self.notifier is not None:
                    self.notifier.notice(
                        paused
                    )  # The desktop shows it as it shows a standing order's need.
        record = self.store.get(task.id)
        if self.on_finished is not None:
            self.on_finished(record)
        if self.notifier is not None:
            self.notifier.task_ended(record)
        return record

    def _let_go(self, task_id: str, executor: Any) -> None:
        """The copy goes once its changes were applied, or are empty, or are kept as the last task;
        otherwise it stays, and is not swept."""
        keep = getattr(executor, "keep_changes_elsewhere", lambda: True)
        if self._applied(executor) or keep():
            kept.discard(task_id)
        else:
            kept.mark_stranded(task_id)

    def _spent(self, executor: Any) -> float:
        """What the attempt cost so far, so that a paused task still counts in the budget."""
        outcome = self._outcome(executor)
        return float(outcome.to_dict().get("cost_usd", 0.0)) if outcome is not None else 0.0

    @staticmethod
    def _outcome(executor: Any) -> Any:
        return getattr(executor, "last_outcome", None)

    def _applied(self, executor: Any) -> bool:
        """Files already written must be reported as such, even after a cancellation."""
        return getattr(self._outcome(executor), "status", None) == "applied"
