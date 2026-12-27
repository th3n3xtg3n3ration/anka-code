# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Specs at the command line: what is shown of them, and running their tasks unattended."""

from __future__ import annotations

import asyncio
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, List, Sequence, Tuple

from rich.console import Console
from rich.markup import escape
from rich.table import Table
from rich.text import Text

from anka.agent import asks, properties, specs
from anka.agent.specs import Spec, SpecError, Task
from anka.cli import together, worktree
from anka.cli.language import counted, t
from anka.cli.ui.palette import LOOK
from anka.cli.ui.style import printable
from anka.cli.worktree import WorktreeError
from anka.company import rules as company_rules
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
    refusal = company_rules.unattended_refusal(t("this plan"))
    if refusal:  # Before the first task: nothing is copied or started.
        console.print(Text(f"! {refusal}"))
        return False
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
        key = f"task:{spec.name}:{task.number}"
        if asks.wants_yes(spec.root, key, task.number, task.ask):
            # Nobody is there to say yes: the task waits, and the work before it is kept.
            asks.park(spec.root, key, task.title)
            waits = t(
                "Task {number} waits for your yes; say yes, go on, and it starts.",
                number=task.number,
            )
            console.print(Text(f"! {waits}"))
            return False
        applied, cost = await _carry_out(
            spec,
            plan,
            task,
            console,
            make_executor,
            budget_usd - spent,
            specs.task_request(spec, task),
        )
        spent += cost
        if not applied:
            return False
        if not everything:
            return True


async def run_redo(
    spec: Spec,
    console: Console,
    make_executor: Callable[[], AutonomousExecutor],
    *,
    budget_usd: float = 5.0,
) -> bool:
    """Redo the tasks that were finished with an old wording of a requirement, and only those.

    Each one gets the old and the new wording in front of its spec text. Stops at the first task
    that is not applied; the rest keep the work they had.
    """
    tasks, changes = specs.redo_list(spec)
    if not tasks:
        console.print(Text(t("Nothing changed since the tasks were finished."), LOOK.muted))
        return True
    show_changes(console, changes, [task.number for task in tasks])
    spent = 0.0
    for task in tasks:
        if budget_usd - spent <= 0:
            console.print(Text(f"! {t('The budget is used up; the other tasks stay open.')}"))
            return False
        applied, cost = await _carry_out(
            spec,
            spec.plan(),
            task,
            console,
            make_executor,
            budget_usd - spent,
            specs.update_request(spec, task, changes),
        )
        spent += cost
        if not applied:
            return False
    console.print(
        Text(counted(len(tasks), "{count} task redone.", "{count} tasks redone."), LOOK.good)
    )
    return True


async def _carry_out(
    spec: Spec,
    plan: Any,
    task: Task,
    console: Console,
    make_executor: Callable[[], AutonomousExecutor],
    budget_usd: float,
    request: str,
) -> Tuple[bool, float]:
    """One task on a copy: its box and its record change only for an applied, tested change.
    While it runs, its record says so; the mark is cleared again even when the run breaks."""
    show_task(console, spec, task)
    specs.mark_running(spec, task)
    try:
        executor = make_executor()
        applied = await executor.execute_autonomous_task(
            request, approval_mode="Autonomous", max_budget_usd=budget_usd
        )
        outcome = executor.last_outcome
        assert outcome is not None
        applied = applied and outcome.status == "applied"
        reopened = specs.settle(spec, plan.states(), task.number if applied else "")
        _record(spec, task, applied, outcome, outcome.checkpoint_id)
    finally:
        specs.clear_running(spec, task.number)
    if not applied:
        show_reopened(console, reopened)
        stays = t("Task {number} stays open.", number=task.number)
        console.print(Text(f"! {stays}", LOOK.warn))
        return False, outcome.usage.cost_usd
    show_done(console, spec, task, reopened)
    return True, outcome.usage.cost_usd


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


GAP_LABELS = {
    "contradiction": "Contradicts another criterion",
    "unclear": "Unclear",
    "missing": "Missing case",
}


def show_gaps(console: Console, gaps: List[Dict[str, Any]]) -> None:
    """Each gap in a few words, with the sentence that could stand in its place."""
    if not gaps:
        console.print(Text(t("No gaps found. Nothing was changed."), LOOK.good))
        return
    for gap in gaps:
        number = gap.get("requirement")
        where = t("Requirement {number}", number=number) if number else t("The whole spec")
        console.print(Text(f"! {where}: {t(GAP_LABELS[gap['kind']])}", LOOK.warn))
        console.print(Text(f"  {t('Proposed')}: {printable(str(gap['text']))}", LOOK.muted))
    console.print(
        Text(t("Nothing was changed. Edit the requirements file to take a sentence."), LOOK.muted)
    )


def show_spent(console: Console, spent: float, budget: float) -> None:
    line = t("Spent ${spent} of the ${budget} budget", spent=f"{spent:.4f}", budget=f"{budget:g}")
    console.print(Text(line, LOOK.muted))


def next_wave(spec: Spec) -> Tuple[int, List[Task]]:
    """The open tasks that may start now, all of the earliest wave; (-1, []) when none is left."""
    plan = spec.plan()
    levels = {
        number: index
        for index, numbers in enumerate(specs.spec_map(spec.root, spec)["waves"])
        for number in numbers
    }
    ready = [
        task for task in plan.steps if not task.done and not task.optional and plan.ready(task)
    ]
    if not ready:
        return -1, []
    first = min(levels.get(task.number, 0) for task in ready)
    return first, [task for task in ready if levels.get(task.number, 0) == first]


def _record(spec: Spec, task: Task, applied: bool, outcome: Any, checkpoint: Any = None) -> None:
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
        checkpoint=checkpoint,
    )


async def run_waves(
    spec: Spec,
    console: Console,
    make_executor: Callable[[Path], AutonomousExecutor],
    *,
    parallel: int,
    budget_usd: float = 5.0,
) -> bool:
    """Carry out every open task, wave by wave. The tasks of one wave run side by side, each in a
    copy of its own, when ``parallel`` allows; the copies that pass together go in together, the
    others are run again one after another in the main folder. Stops at the first task that
    stays open, and when the budget is used up.
    """
    spent = 0.0
    while True:
        _, wave = next_wave(spec)
        if not wave:
            console.print(Text(t("Every task of {name} is done.", name=spec.name), LOOK.muted))
            return True
        if budget_usd - spent <= 0:
            console.print(Text(f"! {t('The budget is used up; the other tasks stay open.')}"))
            return False
        if len(wave) == 1 or parallel < 2:
            ok, cost = await _one_in_main(spec, console, make_executor, wave[0], budget_usd - spent)
            spent += cost
            if not ok:
                return False
            continue
        share = (budget_usd - spent) / len(wave)
        ok, cost = await _side_by_side(spec, console, make_executor, wave, parallel, share)
        spent += cost
        if not ok:
            return False


async def _one_in_main(
    spec: Spec,
    console: Console,
    make_executor: Callable[[Path], AutonomousExecutor],
    task: Task,
    budget: float,
) -> Tuple[bool, float]:
    plan = spec.plan()
    show_task(console, spec, task)
    specs.mark_running(spec, task)
    try:
        executor = make_executor(spec.root)
        applied = await executor.execute_autonomous_task(
            specs.task_request(spec, task), approval_mode="Autonomous", max_budget_usd=budget
        )
        outcome = executor.last_outcome
        assert outcome is not None
        applied = applied and outcome.status == "applied"
        reopened = specs.settle(spec, plan.states(), task.number if applied else "")
        _record(spec, task, applied, outcome)
    finally:
        specs.clear_running(spec, task.number)
    if not applied:
        show_reopened(console, reopened)
        console.print(Text(f"! {t('Task {number} stays open.', number=task.number)}", LOOK.warn))
        return False, outcome.usage.cost_usd
    show_done(console, spec, task, reopened)
    return True, outcome.usage.cost_usd


async def _side_by_side(
    spec: Spec,
    console: Console,
    make_executor: Callable[[Path], AutonomousExecutor],
    wave: List[Task],
    parallel: int,
    budget: float,
) -> Tuple[bool, float]:
    try:
        sessions = [  # In a thread: a copy may set itself up for minutes.
            await asyncio.to_thread(worktree.start, spec.root, worktree.generated_name())
            for _ in wave
        ]
    except WorktreeError:  # Not a Git project, or no copy can be made: one after another.
        ok, spent = True, 0.0
        for task in wave:
            ok, cost = await _one_in_main(spec, console, make_executor, task, budget)
            spent += cost
            if not ok:
                return False, spent
        return True, spent
    gate = asyncio.Semaphore(parallel)
    outcomes: Dict[str, Tuple[bool, Any]] = {}

    async def carry_out(task: Task, session: worktree.Session) -> None:
        async with gate:
            show_task(console, spec, task)
            specs.mark_running(spec, task)
            try:
                executor = make_executor(session.folder)
                applied = await executor.execute_autonomous_task(
                    specs.task_request(spec, task),
                    approval_mode="Autonomous",
                    max_budget_usd=budget,
                )
                outcome = executor.last_outcome
                assert outcome is not None
                outcomes[task.number] = (applied and outcome.status == "applied", outcome)
            finally:
                specs.clear_running(spec, task.number)

    await asyncio.gather(*(carry_out(task, item) for task, item in zip(wave, sessions)))
    spent = sum(outcome.usage.cost_usd for _, outcome in outcomes.values())
    applied_names = {
        task.number: item.name for task, item in zip(wave, sessions) if outcomes[task.number][0]
    }
    together_names: List[str] = []
    if applied_names:
        try:
            trial = together.bring_in(spec.root, list(applied_names.values()))
            together_names = list(trial.included)
        except WorktreeError as exc:
            console.print(Text(f"! {exc}", LOOK.warn))
    if together_names:
        together.remove_brought(spec.root, together_names, lambda _name: True)
    plan = spec.plan()
    before = plan.states()
    again: List[Task] = []
    for task in wave:
        applied, outcome = outcomes[task.number]
        if applied and applied_names[task.number] in together_names:
            reopened = specs.settle(spec, before, task.number)
            _record(spec, task, True, outcome)
            show_done(console, spec, task, reopened)
            before = spec.plan().states()
        elif applied:
            again.append(task)
        else:
            _record(spec, task, False, outcome)
            console.print(
                Text(f"! {t('Task {number} stays open.', number=task.number)}", LOOK.warn)
            )
    for task in again:  # Their copies did not go in together: one after another, here.
        ok, cost = await _one_in_main(spec, console, make_executor, task, budget)
        spent += cost
        if not ok:
            return False, spent
    return all(outcomes[task.number][0] for task in wave), spent
