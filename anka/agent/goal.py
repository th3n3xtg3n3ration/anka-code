# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Goal mode in the console: keep working until a command of the user succeeds.

Only the user sets a goal, with /goal; the model cannot. After each turn the command runs
in the sandbox on a copy of the project. Exit code 0 ends the goal; otherwise the end of
its output becomes the next request. Every way of stopping early is named in the state.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Awaitable, Callable, List, Optional, Set, Tuple

from anka.cli.language import t
from anka.execution.autonomous import condition_request, started_by_command
from anka.execution.changes import decides_tests
from anka.execution.validation import ConditionResult

if TYPE_CHECKING:  # Only for the types; the console passes the real functions in.
    from anka.agent.engine import TurnReport

MAX_TURNS = 10
# Turns in a row without a changed file before the goal is given up.
IDLE_TURNS = 2
# Turn results that end the goal at once: a refused approval, a limit, or a hook's no.
STOP_STATUSES = {"declined": "the user declined an action", "stopped": "the agent stopped"}

Work = Callable[[str, str], Awaitable["TurnReport"]]
Check = Callable[[str], Awaitable[ConditionResult]]
Say = Callable[[str], None]


@dataclass
class Goal:
    """One goal, and how far the work has got."""

    command: str
    task: str = ""
    budget_usd: float = 5.0
    max_turns: int = MAX_TURNS
    turns: int = 0
    # Turns in a row in which no file changed.
    idle: int = 0
    cost_usd: float = 0.0
    met: bool = False
    finished: bool = False
    # Why the goal ended without success; empty when it was met or is still open.
    stopped: str = ""
    # What the command last said, in a few words.
    last: str = ""
    changed: Set[str] = field(default_factory=set)


def parse_goal(argument: str) -> Tuple[str, str]:
    """Split `<command> [-- task]` into the command and the task."""
    # Padded, so that a bare "--" or a "--" at the start also counts as the separator.
    command, _, task = f" {argument.strip()} ".partition(" -- ")
    return command.strip(), task.strip()


def describe_goal(goal: Optional[Goal]) -> List[str]:
    """Return the lines that /goal shows for the current or last goal."""
    if goal is None:
        return [t("No goal. Set one with /goal <command> [-- task].")]
    lines = [
        t("Goal: {command}", command=goal.command),
        t(
            "Turns: {turns} of {max}, ${cost}",
            turns=goal.turns,
            max=goal.max_turns,
            cost=f"{goal.cost_usd:.4f}",
        ),
    ]
    if goal.met:
        lines.append(t("Status: met"))
    elif goal.stopped:
        lines.append(t("Status: stopped, {why}", why=goal.stopped))
    elif goal.finished:
        lines.append(t("Status: stopped"))
    else:
        lines.append(t("Status: working"))
    if goal.last:
        lines.append(t("Last check: {reason}", reason=goal.last))
    return lines


def first_request(goal: Goal) -> str:
    """The first request: the task, if one was given, and the command the work must satisfy."""
    lead = goal.task or "Work on the project until the goal command succeeds."
    return (
        f"{lead}\n\n[The user set a goal: the work is done only when this command succeeds "
        f"(exit code 0) in the sandbox:\n{goal.command}\n"
        "Change the project so that it succeeds; do not weaken what the command checks.]"
    )


def _end(goal: Goal, why: str, say: Say) -> None:
    goal.finished, goal.stopped = True, why
    say(t("Goal stopped: {why}.", why=why))


async def run_goal(goal: Goal, work: Work, check: Check, say: Say) -> None:
    """Work turn after turn until the command succeeds or a limit ends the goal.

    Escape cancels the task that runs this; the goal then records that it was stopped.
    """
    request, typed = first_request(goal), goal.task
    try:
        while True:
            report = await work(request, typed)
            typed = ""  # Later requests come from the command's output, not from the user.
            goal.turns += 1
            goal.cost_usd += report.usage.cost_usd
            goal.idle = 0 if report.changed else goal.idle + 1
            goal.changed.update(report.changed)
            if report.status in STOP_STATUSES:
                return _end(goal, t(STOP_STATUSES[report.status]), say)
            if report.status == "refused":
                return _end(goal, t("a hook refused the request"), say)
            result = await check(goal.command)
            if result.ran and result.met and started_by_command(goal.command, sorted(goal.changed)):
                # The command passes because the work rewrote the script that it runs.
                result = ConditionResult(False, "the change alters what the command runs")
            goal.last = result.reason or t("exit code 0")
            if not result.ran:
                return _end(
                    goal, t("the command cannot be checked: {reason}", reason=result.reason), say
                )
            if result.met:
                goal.met, goal.finished = True, True
                say(t("Goal met after {turns} turns.", turns=goal.turns))
                tests = sorted(path for path in goal.changed if decides_tests(path))
                if tests:  # A test can be made to pass by weakening it; the user should know.
                    files = ", ".join(tests[:5]) + (", …" if len(tests) > 5 else "")
                    say(t("Look at these: the work also changed tests: {files}", files=files))
                return
            if goal.idle >= IDLE_TURNS:
                return _end(goal, t("two turns in a row changed no file"), say)
            if goal.cost_usd >= goal.budget_usd:
                return _end(goal, t("the budget is used up"), say)
            if goal.turns >= goal.max_turns:
                return _end(goal, t("the round limit was reached"), say)
            say(
                t(
                    "Goal check {turn} of {max}: {reason}",
                    turn=goal.turns,
                    max=goal.max_turns,
                    reason=result.reason,
                )
            )
            request = condition_request(goal.command, result)
    except asyncio.CancelledError:
        goal.finished, goal.stopped = True, t("stopped with Esc")
        raise
