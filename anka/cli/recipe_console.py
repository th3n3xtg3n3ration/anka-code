# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The /recipe command of the console: the same recipes as `anka recipe`, as turns of the chat.

Writer steps are turns of the conversation, so /undo takes their changes back; readers are
helpers that change nothing; Esc stops the run and the progress kept so far stays.
"""

from __future__ import annotations

from typing import Any, List, Optional

from rich.text import Text

from anka.agent import recipes
from anka.agent.recipes import Outcome, Progress, Recipe, RecipeError, Runner
from anka.cli import recipe as cli
from anka.cli.language import t
from anka.cli.specs import make_ask
from anka.cli.ui.palette import LOOK
from anka.cli.ui.select import Option
from anka.cli.ui.style import printable
from anka.company import shared
from anka.execution.validation import WorkspaceValidator

USAGE = "Use /recipe, /recipe NAME [words], /recipe continue [NAME], /recipe check NAME or /recipe new <what>"  # noqa: E501
NO_NAME = "There is no recipe named {name}"
PLAN_MODE = "Plan mode changes nothing: leave plan mode to run the writing steps of a recipe"
SAVED = "Saved {path}. /recipe {name} runs it."
ASK_INPUT = "Value for {name}?"
WHICH = "Which recipe?"
AGAIN = "This recipe stopped with steps done. What now?"
START_AGAIN = "Start again"
STOPPED_AT = "The recipe stopped at step {number}. How should it go on?"
REPEAT = "Take back the changes of that step and of the later ones, and do them again"
GO_ON = "Go on from the first step not done"
SAVE_QUESTION = "Save the recipe {name} in .anka/recipes?"
NOTHING = "Nothing was done."


async def command(shell: Any, argument: str) -> None:
    """One /recipe line: a menu, a run, a continue, a check, or a new recipe."""
    words = argument.split()
    head = words[0] if words else ""
    if not words:
        await _menu(shell)
    elif head == "list":
        await _menu(shell)
    elif head == "check" and len(words) == 2:
        _show(shell, _load(shell, words[1]), None)
    elif head == "continue":
        await _continue(shell, words[1] if len(words) > 1 else "")
    elif head == "new":
        await _new(shell, argument.strip()[len("new") :].strip())
    elif len(words) == 2 and words[1] == "again":
        await _again(shell, head)
    elif head.startswith(("/", "-")):
        raise RuntimeError(t(USAGE))
    else:
        await _start(shell, head, words[1:])


def _load(shell: Any, name: str) -> Recipe:
    try:
        return recipes.load(shell.root_path, name)
    except RecipeError as error:
        raise RuntimeError(cli.said(error)) from error


def _show(shell: Any, recipe: Recipe, progress: Optional[Progress]) -> None:
    cli.show_plan(shell.console, recipe, progress)


async def _menu(shell: Any) -> None:
    found, broken = recipes.list_all(shell.root_path)
    for problem in broken:
        shell.console.print(Text(f"! {cli.said(problem)}", LOOK.warn))
    if not found:
        shell.console.print(
            Text(t("No recipes yet: put a file in .anka/recipes or your own folder."), LOOK.muted)
        )
        return
    choice = await shell.screen.choose_async(
        t(WHICH),
        [Option(item.name, f"{item.name}: {cli._plain(item.description)}") for item in found],
    )
    if choice:
        await _start(shell, choice, [])


async def _continue(shell: Any, name: str) -> None:
    if not name:
        names = [
            item.name
            for item in recipes.list_all(shell.root_path)[0]
            if (stored := recipes.load_progress(shell.root_path, item.name)) is not None
            and len(stored.done) < len(item.steps)
        ]
        if not names:
            raise RuntimeError(t("Nothing was run of a recipe in this folder: run it first"))
        choice = await shell.screen.choose_async(t(WHICH), [Option(item, item) for item in names])
        if not choice:
            return
        name = choice
    recipe = _load(shell, name)
    stored = recipes.load_progress(shell.root_path, name)
    if stored is None:
        raise RuntimeError(t(cli.NOTHING_TO_CONTINUE, name=name))
    # Going on keeps every change made so far; only the user knows whether the failed step's are
    # worth keeping. Where nothing was kept, both are the same and nothing is asked.
    redo = recipes.plan_again(recipe, stored) if stored.failed else []
    again = False
    if any(number in stored.done or number in stored.checkpoints for number in redo):
        choice = await shell.screen.choose_async(
            t(STOPPED_AT, number=stored.failed),
            [Option("on", t(GO_ON), key="g"), Option("again", t(REPEAT), key="r")],
        )
        if not choice:
            return
        again = choice == "again"
    await _go(shell, recipe, stored, from_stored=True, again=again)


async def _again(shell: Any, name: str) -> None:
    recipe = _load(shell, name)
    stored = recipes.load_progress(shell.root_path, name)
    if stored is None:
        raise RuntimeError(t(cli.NOTHING_TO_CONTINUE, name=name))
    await _go(shell, recipe, stored, from_stored=True, again=True)


async def _start(shell: Any, name: str, words: List[str]) -> None:
    recipe = _load(shell, name)
    stored = recipes.load_progress(shell.root_path, name)
    if stored is not None and cli._unfinished(recipe, stored):
        choice = await shell.screen.choose_async(
            t(AGAIN),
            [Option("again", t(START_AGAIN), key="s"), Option("on", t(GO_ON), key="g")],
        )
        if not choice:
            return
        if choice == "on":
            await _go(shell, recipe, stored, from_stored=True)
            return
    given = await _inputs(shell, recipe, words)
    if given is None:
        shell.console.print(Text(t(NOTHING), LOOK.muted))
        return
    await _go(shell, recipe, recipes.new_progress(recipe, given), from_stored=False)


async def _inputs(shell: Any, recipe: Recipe, words: List[str]) -> Optional[dict]:
    """One word-string takes the words of the command; several inputs are asked one by one."""
    values = {}
    for position, name in enumerate(recipe.inputs):
        if position == 0 and len(recipe.inputs) == 1 and words:
            values[name] = " ".join(words)
            continue
        typed = await shell.screen.ask_reason(t(ASK_INPUT, name=name))
        if not typed.strip():
            return None
        values[name] = typed.strip()
    return values


async def _go(
    shell: Any, recipe: Recipe, progress: Progress, from_stored: bool, again: bool = False
) -> None:
    stale = progress.digest != recipe.digest or recipes.files_changed(shell.root_path, progress)
    if from_stored and stale:
        shell.console.print(Text(t(cli.CHANGED), LOOK.warn))
        progress.digest = recipe.digest
    planned = recipes.plan_again(recipe, progress) if again else []
    if again and not planned:
        shell.console.print(Text(t(cli.NOTHING_AGAIN), LOOK.good))
        return
    writers = any(
        not step.reader
        for step in recipe.steps
        if step.number not in progress.done or step.number in planned
    )
    if writers and shell.state.mode == "plan":
        raise RuntimeError(t(PLAN_MODE))
    _show(shell, recipe, progress)
    if planned:
        shell.console.print(Text(t(cli.AGAIN_PLAN, steps=", ".join(planned)), LOOK.warn))
    model = shell._model_name()
    money = cli.recipe_money(shell.gateway, recipe, model, shell.root_path)
    budget = cli.budget_of(shell.root_path)
    if recipes.team_needs_yes(recipe):  # The team's recipe: its commands, then one yes.
        for line in recipes.team_lines(recipe):
            shell.console.print(line, markup=False, highlight=False)
        if not await shell._confirmed(t("Run this team recipe for the first time?")):
            return
        shared.approve_recipe(recipe.name, recipe.digest)
    shown = t("recipe {name}", name=recipe.name)
    if money:
        shown = t(
            "recipe {name}, up to {budget} USD in all", name=recipe.name, budget=f"{budget:.2f}"
        )
    if not await shell._confirmed(shown):
        return
    try:
        report = await cli.carry_out(
            shell.console,
            shell.root_path,
            recipe,
            progress,
            budget,
            model=model,
            require_tests=True,
            gateway=shell.gateway,
            runner=console_runner(shell),
            again=again,
        )
    except BaseException:  # Esc stops here as well: what was done stays kept, nothing more.
        recipes.save_progress(shell.root_path, progress)
        raise
    cli.report_outcome(shell.console, recipe, progress, report)


def console_runner(shell: Any) -> Runner:
    """Writer steps as conversation turns, checked by the recipe's check and undone by /undo's store."""
    root = shell.root_path

    async def do(request: str, agent: str, budget: float, _check: str) -> Outcome:
        if agent:
            specialists = recipes.agents_for(root)
            with shell._beside(t("{name} is working", name=agent)):
                outcome = await cli._reader(
                    root, None, shell.gateway, specialists[agent], request, budget
                )
            shell._count(0, outcome.cost)
            return outcome
        store = shell.agent.checkpoints
        before = store.last_change()
        report = await shell._run_agent(request, typed="")
        after = store.last_change()
        made = after["id"] if after and (before is None or after["id"] != before["id"]) else ""
        return Outcome(
            ok=report.status == "done",
            text=report.text,
            cost=report.usage.cost_usd,
            checkpoint=made,
            reason=report.status,
            files={path: recipes.hash_of(root, path) for path in report.changed},
        )

    async def check(command: str) -> tuple:
        result = await WorkspaceValidator(root).condition_async(command, [])
        return result.met, result.output or result.reason

    def undo(checkpoint: str) -> None:
        shell.agent.checkpoints.undo(checkpoint)

    async def ask(step: Any) -> bool:
        # Someone is here: a step marked "ask: true" waits for the user's yes, for this run only.
        return await shell._yes(t(cli.STEP_ASK, number=step.number, title=step.title))

    return Runner(do=do, check=check, undo=undo, ask=ask)


async def _new(shell: Any, what: str) -> None:
    if not what:
        raise RuntimeError(t("Usage: {usage}", usage="/recipe new <what it should do>"))
    ask = make_ask(shell.gateway, shell._model_name())
    with shell._beside(t("Writing")):
        name, text, cost = await cli.write_recipe(ask, what, shell.root_path)
    shell._count(0, cost)
    shell.console.print(Text(t("This is the recipe. Anka saves it only after a yes."), LOOK.muted))
    shell.console.print(Text(printable(text)))  # All of it: from the next start it steers Anka.
    if not await shell._confirmed(t(SAVE_QUESTION, name=name)):
        return
    used, relative = cli.save_new(shell.root_path, name, text)
    shell.console.print(Text(t(SAVED, path=relative, name=used), LOOK.good))
