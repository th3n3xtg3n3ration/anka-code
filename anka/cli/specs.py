"""Specs at the command line: what is shown of them, and running their tasks unattended."""

from __future__ import annotations

from typing import Callable, List

from rich.console import Console
from rich.markup import escape
from rich.table import Table
from rich.text import Text

from anka.agent import specs
from anka.agent.specs import Spec, SpecError, Task
from anka.cli.language import counted, t
from anka.cli.ui.palette import LOOK
from anka.cli.ui.style import printable
from anka.execution.autonomous import AutonomousExecutor


def said(error: SpecError) -> str:
    """A problem with a spec in the console's language."""
    return t(error.text, **error.values)


def progress(spec: Spec) -> str:
    """How far a spec is, in a few words."""
    missing = spec.missing()
    if specs.TASKS in missing:
        return t("still to write: {files}", files=", ".join(missing))
    try:
        plan = spec.plan()
    except SpecError as exc:
        return said(exc)
    done, total = plan.progress
    state = t("{done} of {total} tasks done", done=done, total=total)
    if plan.skipped:
        state += " · " + counted(
            plan.skipped,
            "{count} box without a number is left out",
            "{count} boxes without a number are left out",
        )
    return state


def show_specs(console: Console, found: List[Spec]) -> None:
    table = Table.grid(padding=(0, 2))
    for spec in found:
        table.add_row(
            f"[bold]{escape(spec.name)}[/bold]",
            escape(printable(progress(spec))),
            f"[dim]{escape(printable(spec.relative()))}[/dim]",
        )
    console.print(table)


def show_task(console: Console, spec: Spec, task: Task) -> None:
    """Name the task before it runs: its text comes from a file, not from the user."""
    title = t("Task {number} of {name}", number=task.number, name=spec.name)
    console.print(Text.assemble((title, "bold"), "  ", printable(task.title)), highlight=False)


def show_done(console: Console, spec: Spec, task: Task, reopened: List[str]) -> None:
    done, total = spec.plan().progress
    state = t("{done} of {total} tasks done", done=done, total=total)
    ticked = t("Task {number} is done and ticked", number=task.number)
    console.print(Text.assemble(("✓ ", LOOK.good), ticked, (f"  {state}", LOOK.muted)))
    show_reopened(console, reopened)


def show_reopened(console: Console, reopened: List[str]) -> None:
    if reopened:
        text = t(
            "Boxes the model ticked itself were opened again: {numbers}",
            numbers=", ".join(reopened),
        )
        console.print(Text(f"! {text}", LOOK.warn))


async def run_unattended(
    spec: Spec,
    console: Console,
    make_executor: Callable[[], AutonomousExecutor],
    *,
    number: str = "",
    everything: bool = False,
    budget_usd: float = 5.0,
) -> bool:
    """Carry out open tasks on a copy, one at a time; a box is ticked only for an applied change.

    Stops at the first task that fails, and when the budget for the whole run is used up.
    """
    spent = 0.0
    while True:
        plan = spec.plan()  # Read again each time: the last task may have changed the file.
        task = plan.pick(number)
        if task is None:
            console.print(Text(t("Every task of {name} is done.", name=spec.name), LOOK.muted))
            return True
        if budget_usd - spent <= 0:
            console.print(Text(f"! {t('The budget is used up; the other tasks stay open.')}"))
            return False
        show_task(console, spec, task)
        executor = make_executor()
        applied = await executor.execute_autonomous_task(
            specs.task_request(spec, task),
            approval_mode="Autonomous",
            max_budget_usd=budget_usd - spent,
        )
        outcome = executor.last_outcome
        assert outcome is not None
        spent += outcome.usage.cost_usd
        applied = applied and outcome.status == "applied"
        reopened = specs.settle(spec, plan.states(), task.number if applied else "")
        if not applied:
            show_reopened(console, reopened)
            stays = t("Task {number} stays open.", number=task.number)
            console.print(Text(f"! {stays}", LOOK.warn))
            return False
        show_done(console, spec, task, reopened)
        if not everything:
            return True
