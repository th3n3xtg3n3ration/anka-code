# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/parts: a goal split into parts, each run in a copy of its own, then checked together.

Nothing starts before one yes. Each part is an unattended conversation in its own worktree, so
it can be opened with /resume. Only when every part is done and the tests of all of them
together pass is the result offered to the project, and it goes in as uncommitted changes
that /undo takes back.
"""

from __future__ import annotations

import asyncio
import os
import time
from typing import Any, Dict, List

from rich.text import Text

from anka.agent import Agent
from anka.agent import parts as plans
from anka.agent.engine import _is_local
from anka.agent.parts import Part, PartsError, Plan
from anka.agent.tools import UNATTENDED
from anka.cli import recipe as recipe_cli
from anka.cli import together as copies
from anka.cli import worktree as worktrees
from anka.cli.config.manager import ConfigError, ConfigManager
from anka.cli.language import t
from anka.cli.recipe_console import PLAN_MODE
from anka.cli.specs import make_ask
from anka.cli.ui.palette import LOOK
from anka.cli.ui.style import printable
from anka.conversation.session import SessionManager
from anka.execution.checkpoint import CheckpointStore
from anka.execution.validation import ValidationStatus
from anka.gateway import TaskUsage

DEFAULT_AT_ONCE = 1
RETRY = "The plan you wrote has this error: {error}\nWrite the whole JSON again, corrected."


async def command(shell: Any, argument: str) -> None:
    """One /parts line: its state, a new plan from a goal, or the failed parts again."""
    words = argument.split()
    if not words:
        _show(shell)
    elif words == ["again"]:
        await _again(shell)
    else:
        await _start(shell, argument.strip())


def plan_lines(plan: Plan) -> List[str]:
    """The state of each part, in plain words, one line each."""
    waiting = plan.blocked()
    lines = []
    for part in plan.parts:
        if part.state == plans.WAITING and part.number in waiting:
            state = t("waiting, because a part it needs failed")
        elif part.state == plans.WAITING and part.needs:
            state = t("waiting for part {numbers}", numbers=", ".join(map(str, part.needs)))
        else:
            state = _state_word(part.state)
        line = f"{part.number}. {part.title}: {state}"
        if part.reason:
            line += f". {part.reason}"
        lines.append(line)
    return lines


def _state_word(state: str) -> str:
    return {
        plans.WAITING: t("waiting"),
        plans.WORKING: t("working"),
        plans.DONE: t("done"),
        plans.FAILED: t("failed"),
    }[state]


def _show(shell: Any) -> None:
    plan = plans.load(shell.root_path)
    if plan is None:
        shell.console.print(Text(t("No parts yet. Say /parts with the goal."), LOOK.muted))
        return
    for line in plan_lines(plan):
        shell.console.print(Text(printable(line)))


async def _ask_plan(shell: Any, goal: str) -> List[Part]:
    """The model's split; one more try, with the error of the first, when it is not usable."""
    ask = make_ask(shell.gateway, shell._model_name())
    with shell._beside(t("Splitting the goal into parts")):
        text, cost = await ask(plans.PLAN_SYSTEM, goal)
        shell._count(0, cost)
        try:
            return plans.serialize(plans.parse_plan(text))
        except PartsError as first:
            text, cost = await ask(
                plans.PLAN_SYSTEM,
                f"{goal}\n\n" + t(RETRY, error=t(first.key, **first.values)),
            )
            shell._count(0, cost)
            return plans.serialize(plans.parse_plan(text))


async def _start(shell: Any, goal: str) -> None:
    if shell.state.mode == "plan":
        raise RuntimeError(t(PLAN_MODE))
    try:
        parts = await _ask_plan(shell, goal)
    except PartsError as error:
        raise RuntimeError(t(error.key, **error.values)) from error
    if len(parts) == 1:
        shell.console.print(
            Text(
                printable(
                    t(
                        "One part is enough: {title}. Do it as an ordinary request?",
                        title=parts[0].title,
                    )
                ),
                LOOK.muted,
            )
        )
        return
    plan = plans.make_plan(
        goal, parts, budget=recipe_cli.budget_of(shell.root_path), now=time.time()
    )
    for line in plan_lines(plan):
        shell.console.print(Text(printable(line)))
    model = shell._model_name()
    shown = t("parts for {goal}, up to {budget} USD in all", goal=goal, budget=f"{plan.budget:.2f}")
    if not recipe_cli.money_matters(shell.gateway, model):
        shown = t("parts for {goal}", goal=goal)
    if not await shell._confirmed(shown):
        return
    plans.save(shell.root_path, plan)
    await _run(shell, plan)


async def _again(shell: Any) -> None:
    plan = plans.load(shell.root_path)
    if plan is None:
        raise RuntimeError(t("No parts yet. Say /parts with the goal."))
    failed = plan.failed()
    if not failed:
        shell.console.print(Text(t("No part failed: nothing to do again"), LOOK.good))
        return
    if not await shell._confirmed(t("the failed parts again")):
        return
    for part in plan.parts:
        if part.number in failed:
            part.state, part.reason, part.pid = plans.WAITING, "", 0
    plans.save(shell.root_path, plan)
    await _run(shell, plan)


def _at_once(root: Any, model: str) -> int:
    if _is_local(model):
        return DEFAULT_AT_ONCE  # A local model takes turns.
    try:
        return max(1, ConfigManager(root).load_config().agents.at_once)
    except ConfigError:
        return DEFAULT_AT_ONCE


async def _run(shell: Any, plan: Plan) -> None:
    """Start every part whose needs are done, at most agents.at_once at a time, until none is left."""
    root = shell.root_path
    model = shell._model_name()
    gate = asyncio.Semaphore(_at_once(root, model))
    share = plan.budget / len(plan.parts) if plan.budget > 0 else None
    running: Dict[int, asyncio.Future] = {}
    try:
        while True:
            for part in plan.ready():
                if part.number not in running:
                    running[part.number] = asyncio.ensure_future(
                        _one(shell, plan, part, gate, model, share)
                    )
            if not running:
                break
            await asyncio.wait(list(running.values()), return_when=asyncio.FIRST_COMPLETED)
            for number in [n for n, future in running.items() if future.done()]:
                del running[number]
    except BaseException:  # Esc or a stop: what is done stays; the rest waits for /parts again.
        for future in running.values():
            future.cancel()
        raise
    finally:
        plans.save(root, plan)
    await _finish(shell, plan)


async def _one(
    shell: Any, plan: Plan, part: Part, gate: asyncio.Semaphore, model: str, share: Any
) -> None:
    root = shell.root_path
    async with gate:
        part.state, part.reason, part.pid = plans.WORKING, "", os.getpid()
        part.worktree = part.worktree or f"part{part.number}-{plan.key}"
        plans.save(root, plan)
        try:
            ok, reason = await _work(shell, plan, part, model, share)
        except asyncio.CancelledError:
            part.state, part.reason, part.pid = plans.FAILED, t("stopped before it finished"), 0
            plans.save(root, plan)
            raise
        except Exception as error:  # One part's failure is its own; the others go on.
            ok, reason = False, str(error) or t("Failed")
        part.state = plans.DONE if ok else plans.FAILED
        part.reason, part.pid = ("" if ok else reason), 0
        plans.save(root, plan)


def _path_of(root: Any, name: str) -> Any:
    for entry_name, _branch, path, _changed in worktrees.listing(root):
        if entry_name == name:
            return path
    raise RuntimeError(t("No worktree named {name} was made by Anka here", name=name))


def _join_needs(plan: Plan, part: Part, folder: Any, root: Any) -> None:
    for number in part.needs:
        source = plan.part(number)
        verdict = copies.join(folder, _path_of(root, source.worktree), source.worktree)
        if not verdict.clean:
            raise RuntimeError(
                t(
                    "Part {number} could not start from part {source}: {reason}",
                    number=part.number,
                    source=number,
                    reason=verdict.reason or ", ".join(verdict.conflicts),
                )
            )


def _request(plan: Plan, part: Part) -> str:
    files = ", ".join(part.files) or "-"
    return (
        f"This is part {part.number} of {len(plan.parts)} of one goal. Other parts work on the "
        f"same project, each in a copy of its own. Goal: {plan.goal}\n"
        f"Your part: {part.title}. {part.task}\n"
        f"Files it expects to touch: {files}. Change only what this part needs, and keep the "
        "tests of what you change passing."
    )


async def _work(shell: Any, plan: Plan, part: Part, model: str, share: Any) -> tuple:
    root = shell.root_path
    session = await asyncio.to_thread(worktrees.start, root, part.worktree)
    await asyncio.to_thread(_join_needs, plan, part, session.path, root)
    agent = Agent(
        shell.gateway,
        session.path,
        session_manager=SessionManager(),
        checkpoints=CheckpointStore(session.path),
        max_budget_usd=share,
    )
    usage = TaskUsage()
    try:
        report = await agent.run(_request(plan, part), model=model, mode=UNATTENDED, into=usage)
    finally:
        shell._count(0, usage.cost_usd)
        part.session = agent.sessions.get_or_create_session().session_id
    return report.status == "done", "" if report.status == "done" else report.status


async def _finish(shell: Any, plan: Plan) -> None:
    root = shell.root_path
    for line in plan_lines(plan):
        shell.console.print(Text(printable(line)))
    if not plan.finished():
        shell.console.print(
            Text(t("The copies of the failed parts stay. /parts again does them again."), LOOK.warn)
        )
        return
    try:
        result = await asyncio.to_thread(copies.check, root, [p.worktree for p in plan.parts])
    except worktrees.WorktreeError as error:
        raise RuntimeError(str(error)) from error
    for line in copies.describe(result):
        shell.console.print(Text(printable(line)))
    passed = result.tests is not None and result.tests.status == ValidationStatus.PASSED
    if not (result.included and passed):
        return
    if not await shell._confirmed(t("bringing in the result of all parts")):
        shell.console.print(Text(t("Nothing was brought in."), LOOK.muted))
        return
    try:
        result = await asyncio.to_thread(copies.apply, result)
    except worktrees.WorktreeError as error:
        raise RuntimeError(str(error)) from error
    plan.brought = True
    plans.save(root, plan)
    shell.console.print(
        Text(
            t(
                "Brought in {count} files as uncommitted changes; anka undo takes them back",
                count=len(result.brought),
            ),
            LOOK.good,
        )
    )
