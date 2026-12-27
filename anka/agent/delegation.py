# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Running sub-agents side by side: their tasks, one shared budget, live progress.

The engine starts each sub-agent. This module checks what was asked, counts what the
batch spends together, shows the batch as it runs, and makes sure that nothing is
left "running" when the request ends or is cancelled.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from anka.agent.events import AgentEvents
from anka.agent.research import HelperEvents
from anka.agent.specialists import Specialist
from anka.agent.subagents import (
    MAX_PARALLEL,
    MODES,
    STOPPED_BY_USER,
    SubAgent,
    SubAgentLedger,
    clip,
    diff_of,
)
from anka.cli.language import t
from anka.conversation.tools import ToolError
from anka.execution.changes import FileChange
from anka.gateway import BudgetExceededError, GatewayResponse, TaskUsage

# What the parent reads of a sub-agent's answer is cut to this, see subagents.
MAX_BOARD_CHARS = 240
Runner = Callable[
    [SubAgent, Dict[str, Any], "SharedBudget", AgentEvents],
    Awaitable[Tuple[str, str, List[FileChange]]],
]


def parse_tasks(
    args: Mapping[str, Any], specialists: Mapping[str, Specialist], most: int = MAX_PARALLEL
) -> List[Dict]:
    """Check the tasks of one call; a single task in the old form counts as one."""
    raw = args.get("tasks")
    if raw is None and args.get("task") is not None:
        raw = [{"task": args.get("task"), "mode": args.get("mode")}]
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list) or not 1 <= len(raw) <= most:
        raise ToolError(f"tasks must be a list of 1 to {most} tasks")
    tasks: List[Dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, dict):
            raise ToolError("each task must be an object with task and mode")
        mode = str(entry.get("mode") or "").strip().lower()
        if mode not in MODES:
            raise ToolError(f"mode must be one of: {', '.join(MODES)}")
        task = str(entry.get("task") or "").strip()
        if not task:
            raise ToolError("the task must not be empty")
        agent = str(entry.get("agent") or "").strip().lower()
        specialist = None
        if agent:
            specialist = specialists.get(agent)
            if specialist is None:
                known = ", ".join(sorted(specialists)) or "none"
                raise ToolError(f"there is no agent named {agent}; the agents are: {known}")
        tasks.append(
            {
                "task": task,
                "mode": mode,
                "name": str(entry.get("name") or ""),
                "specialist": specialist,
            }
        )
    return tasks


class SharedBudget:
    """What the sub-agents of one batch may spend together, counted as they spend."""

    def __init__(self, limit: Optional[float]) -> None:
        self.limit = limit
        self.spent = 0.0

    def exhausted(self) -> bool:
        return self.limit is not None and self.spent >= self.limit

    def add(self, cost: float) -> None:
        self.spent += max(0.0, cost)


class PooledUsage(TaskUsage):
    """A sub-agent's usage, which also counts against the shared budget as it arrives.

    Requests already under way when the budget runs out may still finish; no new
    request starts once it is used up.
    """

    def __init__(self, pool: SharedBudget, item: Optional[SubAgent] = None) -> None:
        super().__init__()
        self.item = item
        self.pool = pool

    def check_budget(self) -> None:
        if self.pool.exhausted():
            raise BudgetExceededError(
                f"The sub-agents' budget of ${self.pool.limit:.4f} is used up"
            )

    def record(self, response: GatewayResponse) -> None:
        super().record(response)
        if self.item is not None:  # Shown live in /agents.
            self.item.cost += max(0.0, response.cost_usd)
        self.pool.add(response.cost_usd)
        if self.pool.limit is not None and self.pool.spent > self.pool.limit:
            raise BudgetExceededError(
                f"Sub-agents' budget exceeded: spent ${self.pool.spent:.4f} "
                f"of ${self.pool.limit:.4f}"
            )


class Board:
    """The sub-agents of a batch, as one short live line for the console."""

    def __init__(self, show: Callable[[str], None]) -> None:
        self.show = show
        self.lines: Dict[int, str] = {}

    def update(self, number: int, text: str) -> None:
        self.lines[number] = text
        parts = " · ".join(f"#{key} {value}" for key, value in self.lines.items())
        self.show(clip(t("Sub-agents: {parts}", parts=parts), MAX_BOARD_CHARS))


class SubAgentEvents(HelperEvents):
    """Show what a sub-agent looks at, and keep the batch's line up to date."""

    def __init__(self, item: SubAgent, show: Callable[[str], None], board: Board) -> None:
        super().__init__(item.number, show)
        self.item, self.board = item, board

    def tool_started(self, name: str, args: Dict[str, Any]) -> None:
        super().tool_started(name, args)
        self.item.step = name.replace("_", " ")
        self.board.update(self.item.number, f"{t(self.item.mode)}: {name.replace('_', ' ')}")


async def run_batch(
    ledger: SubAgentLedger,
    tasks: Sequence[Dict[str, Any]],
    runner: Runner,
    parent: AgentEvents,
    shared: SharedBudget,
    limit: int,
    seconds: float,
) -> List[str]:
    """Run the tasks at the same time; return their reports in the order asked.

    One failing does not stop the others. A cancelled request stops them all.
    """
    board = Board(parent.working)
    items = [
        ledger.start(task["mode"], task["task"], task.get("name", ""), _agent_name(task))
        for task in tasks
    ]
    free = asyncio.Semaphore(limit)

    async def one(item: SubAgent, task: Dict[str, Any]) -> str:
        item.started = time.monotonic()
        events = SubAgentEvents(item, parent.tool_output, board)
        parent.notice(
            t(
                "Sub-agent {number} started ({mode}): {task}",
                number=item.number,
                mode=t(item.mode),
                task=item.task,
            )
        )
        board.update(item.number, t("waiting"))
        answer, changes = "", []
        try:
            async with free:
                if shared.exhausted():
                    raise BudgetExceededError("the budget ran out before it started")
                item.status, answer, changes = await asyncio.wait_for(
                    runner(item, task, shared, events), seconds
                )
        except asyncio.TimeoutError:
            item.status, answer = "timed out", "(timed out)"
        except BudgetExceededError as exc:  # Before RuntimeError, which it is too.
            item.status, answer = "budget", f"(budget: {exc})"
        except RuntimeError as exc:
            item.status, answer = "failed", f"(failed: {exc})"
        except asyncio.CancelledError:
            if not item.stop_asked:  # The whole request was cancelled: the batch goes too.
                item.status = "cancelled"
                raise
            # The user stopped this one alone: nothing of it is kept, the others go on.
            item.status, answer, changes = "stopped", STOPPED_BY_USER, []
        finally:
            board.update(item.number, t(item.status))
            parent.notice(
                t(
                    "Sub-agent {number} finished: {status}",
                    number=item.number,
                    status=t(item.status),
                )
            )
        kept = bool(changes) and ledger.keep(item, changes)
        item.changed = [change.path for change in changes]
        return report_of(item, answer, changes, kept)

    tasks_running = [asyncio.ensure_future(one(item, task)) for item, task in zip(items, tasks)]
    for item, future in zip(items, tasks_running):
        item.task_ref = future
    try:
        return list(await asyncio.gather(*tasks_running))
    except asyncio.CancelledError:
        for task in tasks_running:
            task.cancel()
        await asyncio.gather(*tasks_running, return_exceptions=True)
        raise
    finally:
        for item in items:
            if item.status == "running":
                item.status = "cancelled"


def _agent_name(task: Mapping[str, Any]) -> str:
    specialist: Optional[Specialist] = task.get("specialist")
    return specialist.name if specialist is not None else ""


def report_of(
    item: SubAgent, answer: str, changes: Sequence[FileChange], kept: bool = False
) -> str:
    """What the parent reads of a sub-agent: its answer, and its changes to the copy."""
    lines = [f"Sub-agent {item.number} ({item.mode}) {item.status}.", "", clip(answer, 4_000)]
    if item.mode != "write":
        return "\n".join(lines).rstrip()
    if not changes:
        return "\n".join([*lines, "", "It changed no files."]).rstrip()
    names = ", ".join(item.changed)
    if not kept:
        return "\n".join(
            [
                *lines,
                "",
                f"It changed {len(changes)} file(s) in its copy: {names}, but the changes are "
                "too large to keep, so they cannot be applied.",
            ]
        )
    return "\n".join(
        [
            *lines,
            "",
            f"It changed {len(changes)} file(s) in its copy: {names}.",
            "NOTHING was applied to the project. Apply them with apply_delegated "
            f"{item.number}; the user approves each file that needs approval.",
            "",
            diff_of(changes),
        ]
    ).rstrip()
