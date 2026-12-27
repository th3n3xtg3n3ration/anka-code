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
from anka.execution.validation import ValidationStatus, WorkspaceValidator
from anka.execution.workspace_copy import workspace_files
from anka.gateway import TaskUsage
from anka.private_files import is_private, patterns_for

DEFAULT_AT_ONCE = 1
MAX_NAMES = 300  # File names the model sees when it splits a goal.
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


def _line(plan: Plan, part: Part) -> str:
    return plan_lines(plan)[part.number - 1]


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
            line += f". {t(part.reason) if part.reason == plans.STOPPED else part.reason}"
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


def _files_of(root: Any) -> str:
    """The project's files by name, so that the model can say what each part touches."""
    hidden = patterns_for(root)
    names = [
        path.as_posix() for path in workspace_files(root) if not is_private(path.as_posix(), hidden)
    ]
    more = f"\n(and {len(names) - MAX_NAMES} more)" if len(names) > MAX_NAMES else ""
    return "\n".join(sorted(names, key=lambda name: (name.count("/"), name))[:MAX_NAMES]) + more


def _refuse_two(plan: Any) -> None:
    if plans.at_work_elsewhere(plan):
        raise RuntimeError(t("Another window works on the parts of this project now"))


def _money(shell: Any, usd: float) -> str:
    """What to add to a question: the most it may cost, or nothing when it costs no money."""
    if not recipe_cli.money_matters(shell.gateway, shell._model_name()):
        return ""
    return t(", up to {budget} USD in all", budget=f"{usd:.2f}")


async def _ask_plan(shell: Any, goal: str) -> List[Part]:
    """The model's split; one more try, with the error of the first, when it is not usable."""
    ask = make_ask(shell.gateway, shell._model_name())
    names = await asyncio.to_thread(_files_of, shell.root_path)
    request = f"Goal: {goal}\n\nFiles of the project:\n{names}"
    with shell._beside(t("Splitting the goal into parts")):
        text, cost = await ask(plans.PLAN_SYSTEM, request)
        shell._count(0, cost)
        try:
            return plans.parse_plan(text)
        except PartsError as first:
            wrong = first.key.format(**first.values)
            text, cost = await ask(plans.PLAN_SYSTEM, f"{request}\n\n{RETRY.format(error=wrong)}")
            shell._count(0, cost)
            return plans.parse_plan(text)


async def _start(shell: Any, goal: str) -> None:
    if shell.state.mode == "plan":
        raise RuntimeError(t(PLAN_MODE))
    _refuse_two(plans.load(shell.root_path))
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
    if await asyncio.to_thread(copies.unsaved, shell.root_path):
        shell.console.print(
            Text(t("Your uncommitted changes are not in the copies: commit them first"), LOOK.warn)
        )
    shown = t("parts for {goal}", goal=goal) + _money(shell, plan.budget)
    if not await shell._confirmed(shown):
        return
    plans.save(shell.root_path, plan)
    await _run(shell, plan)


async def _again(shell: Any) -> None:
    plan = plans.load(shell.root_path)
    if plan is None:
        raise RuntimeError(t("No parts yet. Say /parts with the goal."))
    if shell.state.mode == "plan":
        raise RuntimeError(t(PLAN_MODE))
    _refuse_two(plan)
    if plan.brought:
        shell.console.print(Text(t("These parts are in your project already"), LOOK.good))
        return
    todo = [part for part in plan.parts if part.state != plans.DONE]
    if not todo:  # Such as after a No, or a repair by hand in one of the copies.
        await _finish(shell, plan)
        return
    share = plan.budget / len(plan.parts)
    shown = t("the parts that are not done") + _money(shell, share * len(todo))
    if not await shell._confirmed(shown):
        return
    for part in todo:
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
            # Shows that work goes on, and lets Esc stop it.
            with shell._beside(t("Working on the parts")):
                await asyncio.wait(list(running.values()), return_when=asyncio.FIRST_COMPLETED)
            for number in [n for n, future in running.items() if future.done()]:
                del running[number]
    except BaseException:  # Esc or a stop: what is done stays; the rest waits for /parts again.
        for future in running.values():
            future.cancel()
        await asyncio.gather(*running.values(), return_exceptions=True)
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
        shell.console.print(Text(printable(_line(plan, part)), LOOK.muted))
        try:
            ok, reason = await _work(shell, plan, part, model, share)
        except asyncio.CancelledError:
            part.state, part.reason, part.pid = plans.FAILED, plans.STOPPED, 0
            plans.save(root, plan)
            raise
        except Exception as error:  # One part's failure is its own; the others go on.
            ok, reason = False, str(error) or t("Failed")
        part.state = plans.DONE if ok else plans.FAILED
        part.reason, part.pid = ("" if ok else reason), 0
        plans.save(root, plan)
        shell.console.print(Text(printable(_line(plan, part)), LOOK.good if ok else LOOK.warn))


def _join_needs(plan: Plan, part: Part, folder: Any) -> None:
    for number in part.needs:
        source = plan.part(number)
        verdict = copies.join(folder, source.commit, source.worktree)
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
    await asyncio.to_thread(_join_needs, plan, part, session.path)
    mine, validation = shell.agent, shell.cfg.validation
    agent = Agent(
        shell.gateway,
        session.path,
        session_manager=SessionManager(),
        validator=WorkspaceValidator(session.path, validation.commands, validation.timeout_seconds),
        max_repairs=validation.max_repairs,
        checkpoints=CheckpointStore(session.path),
        max_budget_usd=share,
        # The rules of the console: a part is never allowed more than the user's own agent.
        permissions=mine.toolbox.permissions,
        policy=mine.toolbox.policy,
        hooks=mine.toolbox.hooks,
        notes=mine.toolbox.notes.reader() if mine.toolbox.notes is not None else None,
        formatters=mine.formatters,
        linters=mine.linters,
        other_rules=mine.other_rules,
    )
    agent.toolbox.private = list(mine.toolbox.private)
    agent.toolbox.project = root  # A private file is known by its place in the project too.
    agent.effort = mine.effort
    agent.model_pinned = mine.model_pinned
    # Nobody watches a part: it waits for the free sources as the console does.
    agent.free_wait_limit = mine.free_wait_limit
    usage = TaskUsage()
    try:
        report = await agent.run(_request(plan, part), model=model, mode=UNATTENDED, into=usage)
    finally:
        shell._count(0, usage.cost_usd)
        part.session = agent.sessions.get_or_create_session().session_id
        agent.toolbox.close()
    if report.status != "done":
        return False, report.status
    part.commit = await asyncio.to_thread(copies.snapshot, session.path, part.worktree)
    return True, ""


def _start_later(plan: Plan, result: Any) -> bool:
    """Let each part that conflicts with the others wait for them, and begin in a new copy."""
    before = {part.number for part in plan.last() if part.worktree in result.included}
    found = False
    for part in plan.last():
        verdict = result.combined.get(part.worktree)
        if verdict is None:
            continue
        part.needs = tuple(sorted({*part.needs, *before}))
        # The old copy stays: what it holds may be wanted.
        part.worktree, part.commit = f"part{part.number}-{plan.key}-{len(part.needs)}", ""
        part.state = plans.FAILED
        part.reason = t("conflicts in {files}", files=", ".join(verdict.conflicts))
        before.add(part.number)
        found = True
    return found


async def _finish(shell: Any, plan: Plan) -> None:
    root = shell.root_path
    for line in plan_lines(plan):
        shell.console.print(Text(printable(line)))
    if not plan.finished():
        shell.console.print(
            Text(t("The copies of the failed parts stay. /parts again does them again."), LOOK.warn)
        )
        return
    names = [part.worktree for part in plan.last()]
    try:
        with shell._beside(t("Trying the parts together")):
            result = await asyncio.to_thread(copies.check, root, names)
    except worktrees.WorktreeError as error:
        raise RuntimeError(str(error)) from error
    for line in copies.describe(result):
        shell.console.print(Text(printable(line)))
    if set(result.included) != set(names):
        # Never only some of them: half a goal is not what the user said yes to.
        if _start_later(plan, result):
            plans.save(root, plan)
            shell.console.print(
                Text(
                    t(
                        "/parts again does a part that conflicts anew, from the result of the others."
                    ),
                    LOOK.warn,
                )
            )
        return
    status = result.tests.status if result.tests is not None else ValidationStatus.NOT_RUN
    if status == ValidationStatus.FAILED:
        shell.console.print(
            Text(t("Repair it in the copy that brings it, then say /parts again."), LOOK.warn)
        )
        return
    shown = t("bringing in the result of all parts")
    if status != ValidationStatus.PASSED:
        shown = t("bringing in the result of all parts, which no test has checked")
    if not await shell._confirmed(shown):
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
