"""Specs at the command line: what is shown of them, and running their tasks unattended."""

from __future__ import annotations

from collections import Counter
from typing import Any, Callable, Dict, List, Sequence, Tuple

from rich.console import Console
from rich.markup import escape
from rich.table import Table
from rich.text import Text

from anka.agent import properties, specs
from anka.agent.specs import Spec, SpecError, Task
from anka.cli.language import counted, t
from anka.cli.ui.palette import LOOK
from anka.cli.ui.style import printable
from anka.execution.autonomous import AutonomousExecutor
from anka.gateway import GatewayRequest
from anka.gateway.router import FREE_MODEL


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
    if checked := checks_summary(spec):
        state += " · " + checked
    return state


def checks_summary(spec: Spec) -> str:
    """How the last property check of a spec came out, in a few words; nothing if never run."""
    stored = properties.load(spec)
    if stored is None:
        return ""
    if properties.out_of_date(spec, stored):
        return t("requirements: out of date, checked {time}", time=stored.checked_at)
    counts = Counter(str(item.get("verdict", "")) for item in stored.results)
    parts = [f"{count} {t(verdict)}" for verdict, count in counts.items()]
    return t("requirements: {summary}", summary=", ".join(parts)) if parts else ""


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


def show_changes(console: Console, changes: List[Dict[str, str]], numbers: List[str]) -> None:
    """What the requirements said and say now, one line each, then the tasks that are redone."""
    for item in changes:
        head = t("Requirement {number} changed", number=item["n"])
        console.print(Text(f"! {head}", LOOK.warn))
        for label, text in (("It said", item["said"]), ("It says now", item["says"])):
            first = next((line for line in text.splitlines() if line.strip()), "")
            line = f"{t(label)}: {printable(first[:200])}"
            console.print(Text(f"  {line}", LOOK.muted))
    tasks = t("Tasks finished with the old text: {numbers}", numbers=", ".join(numbers))
    console.print(Text(tasks, LOOK.muted))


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
        validation = outcome.validation
        names = validation.commands if validation is not None else []
        added, removed = specs.line_counts(outcome.diff, spec.relative() + "/")
        specs.record_task(
            spec,
            task,
            applied,
            files=outcome.files,
            added=added,
            removed=removed,
            tests=names,
            proof={"tests_prove_change": outcome.tests_prove_change},
            checkpoint=outcome.checkpoint_id,
        )
        if not applied:
            show_reopened(console, reopened)
            stays = t("Task {number} stays open.", number=task.number)
            console.print(Text(f"! {stays}", LOOK.warn))
            return False
        show_done(console, spec, task, reopened)
        if not everything:
            return True


def make_ask(gateway: Any, model: str) -> Callable[[str, str], Any]:
    """One question to the model, as the property check asks it; the answer comes with its cost."""

    async def ask(system: str, text: str) -> Tuple[str, float]:
        response = await gateway.execute_request(
            GatewayRequest(
                prompt=text,
                system_prompt=system,
                model_name=model,
                max_tokens=4_096,
                timeout_seconds=120.0,
                # A model that was named must not be replaced by one that costs money.
                allow_fallbacks=model == FREE_MODEL,
            )
        )
        return response.text, float(response.cost_usd or 0.0)

    return ask


def show_checks(console: Console, outcomes: Sequence[properties.Outcome]) -> None:
    """One line per requirement; only a run that passed and was checked says "holds"."""
    for item in outcomes:
        number = item.number
        if item.verdict == properties.HOLDS:
            line = t(
                "Requirement {number} holds. The property fails for {caught} of {tried} changed "
                "copies of the code.",
                number=number,
                caught=item.caught,
                tried=item.tried,
            )
            console.print(Text.assemble(("✓ ", LOOK.good), printable(line)))
        elif item.verdict == properties.FAILS:
            line = t(
                "Requirement {number} fails for: {input}",
                number=number,
                input=printable(item.input),
            )
            console.print(Text(f"✗ {line}", LOOK.warn))
        else:
            head = t("Requirement {number}: {verdict}", number=number, verdict=t(item.verdict))
            detail = printable(t(item.why)) if item.why else ""
            console.print(Text(f"! {head}" + (f": {detail}" if detail else ""), LOOK.warn))


def show_spent(console: Console, spent: float, budget: float) -> None:
    line = t("Spent ${spent} of the ${budget} budget", spent=f"{spent:.4f}", budget=f"{budget:g}")
    console.print(Text(line, LOOK.muted))
