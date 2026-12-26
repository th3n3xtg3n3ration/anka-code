# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Recipes at the command line: list them, show the plan, run them, and go on after a stop."""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import typer
from rich.console import Console
from rich.markup import escape
from rich.text import Text

from anka.agent import Agent, recipes
from anka.agent.recipes import Outcome, Recipe, RecipeError, Report, Runner, Step
from anka.agent.specialists import SPECIALIST_TOOLS, Specialist, find_specialists
from anka.cli.credentials import CredentialManager
from anka.cli.language import t
from anka.cli.ui.palette import LOOK
from anka.cli.ui.style import printable
from anka.conversation.session import SessionManager
from anka.execution.autonomous import AutonomousExecutor
from anka.execution.checkpoint import CheckpointStore
from anka.execution.validation import WorkspaceValidator
from anka.gateway import AIGateway, TaskUsage

NO_SUCH_AGENT = "Step {number} names an agent that is not set up: {agent}"
NOTHING_TO_CONTINUE = "Nothing was run of {name} in this folder: run it first"
CHANGED = (
    "The recipe's text or its files changed since the last run; the steps done keep their results."  # noqa: E501
)
ASK = "Run it? A paid model may be used, up to {budget} USD in all. Type y to go on: "
REFUSED = "Nothing runs without a yes: answer in a terminal, or pass --yes."
STOPPED = "! Step {number} stopped: {why}. {done} of {total} steps are done; anka recipe continue {name} goes on."  # noqa: E501
WHY = {
    "budget": "the budget is used up",
    "check": "its check still fails after {tries} tries",
    "not applied": "its change was not kept",
}
DONE = "Recipe {name} is done: {total} steps."
DONE_OF = "{done} of {total} done"
START = "Step {number} {title}, try {attempt}"
RETRY = "Step {number}: the check failed; one more try."
KEPT = "Step {number}: its change could not be taken back, because the files changed meanwhile; it stays."
PLAN = "Recipe {name}: {description}"
LINE = "  {number}. {title}{kind}"
READER = " (agent: {agent})"
CHECK = "     check: {command}"


def said(error: RecipeError) -> str:
    """A problem with a recipe in the console's language."""
    return t(error.text, **error.values)


def _plain(text: str) -> str:
    return printable(text).replace("\n", " ")


def _reason(text: str) -> str:
    """The first line of a reason, short; a model's sentence does not end with a second full stop."""
    first = _plain(text).strip().split("\n")[0][:160]
    return first.rstrip(".")


def show_plan(console: Console, recipe: Recipe, progress: Optional[recipes.Progress]) -> None:
    done = len(progress.done) if progress is not None else 0
    console.print(
        Text(t(PLAN, name=recipe.name, description=_plain(recipe.description)), LOOK.muted)
    )
    for step in recipe.steps:
        kind = t(READER, agent=_plain(step.agent)) if step.reader else ""
        mark = "✓ " if progress is not None and step.number in progress.done else "  "
        line = t(LINE, number=step.number, title=_plain(step.title), kind=kind)
        console.print(escape(f"{mark}{line[2:]}"))
        if step.check:
            console.print(escape(t(CHECK, command=_plain(step.check))), style=LOOK.muted)
    if done:
        console.print(Text(t(DONE_OF, done=done, total=len(recipe.steps)), LOOK.muted))


def _check_agents(recipe: Recipe, workspace: Path) -> Dict[str, Specialist]:
    specialists = find_specialists(workspace)
    for step in recipe.steps:
        if step.reader and step.agent not in specialists:
            raise RecipeError(NO_SUCH_AGENT, number=step.number, agent=step.agent)
    return specialists


def make_runner(
    workspace: Path,
    console: Console,
    model: Optional[str],
    require_tests: bool,
    specialists: Dict[str, Specialist],
) -> Runner:
    """Steps on the real engine: writers as an autonomous task on a copy, readers as a helper."""

    async def do(request: str, agent: str, budget: float) -> Outcome:
        if agent:
            return await _reader(workspace, model, specialists[agent], request, budget)
        executor = AutonomousExecutor(
            root_path=workspace,
            console=console,
            model_name=model,
            require_tests=require_tests,
        )
        done = await executor.execute_autonomous_task(
            request, approval_mode="Autonomous", max_budget_usd=budget
        )
        outcome = executor.last_outcome
        assert outcome is not None
        return Outcome(
            ok=done and outcome.status == "applied",
            text=outcome.text,
            cost=outcome.usage.cost_usd,
            checkpoint=outcome.checkpoint_id or "",
            reason=outcome.error or "not applied",
        )

    async def check(command: str) -> Tuple[bool, str]:
        result = await WorkspaceValidator(workspace).condition_async(command, [])
        return result.met, result.output or result.reason

    def undo(checkpoint: str) -> None:
        CheckpointStore(workspace).undo(checkpoint)

    return Runner(do=do, check=check, undo=undo)


async def _reader(
    workspace: Path, model: Optional[str], specialist: Specialist, request: str, budget: float
) -> Outcome:
    gateway = AIGateway(credential_manager=CredentialManager())
    usage = TaskUsage()
    with tempfile.TemporaryDirectory(prefix="anka-recipe-") as folder:
        helper = Agent(
            gateway,
            workspace,
            session_manager=SessionManager(Path(folder) / "sessions"),
            checkpoints=CheckpointStore(workspace, Path(folder) / "checkpoints"),
            max_budget_usd=budget,
        )
        helper.toolbox.only = SPECIALIST_TOOLS
        helper.instructions = specialist.instructions
        helper.effort = specialist.effort or helper.effort
        try:
            found = await helper.run(
                request,
                model=specialist.model or model or gateway.default_model(),
                mode="research",
                into=usage,
            )
        except RuntimeError as exc:
            return Outcome(ok=False, cost=usage.cost_usd, reason=str(exc))
        finally:
            helper.toolbox.close()
    return Outcome(ok=True, text=found.text or "(no answer)", cost=usage.cost_usd)


async def _go(
    console: Console,
    workspace: Path,
    recipe: Recipe,
    progress: recipes.Progress,
    runner: Runner,
    budget: float,
) -> Report:
    total = len(recipe.steps)

    def save(current: recipes.Progress) -> None:
        recipes.save_progress(workspace, current)
        console.print(Text(f"  ✓ {len(current.done)}/{total}", LOOK.good))

    def announce(step: Step, status: str, attempt: int) -> None:
        if status == "start":
            line = t(START, number=step.number, title=_plain(step.title), attempt=attempt)
            console.print(Text(line, LOOK.muted))
        elif status == "kept":
            console.print(Text(t(KEPT, number=step.number), LOOK.warn))
        else:
            console.print(Text(t(RETRY, number=step.number), LOOK.warn))

    recipes.save_progress(workspace, progress)
    return await recipes.run(recipe, progress, runner, budget, save, announce)


def _confirm(console: Console, budget: float) -> bool:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        console.print(Text(t(REFUSED), LOOK.warn))
        return False
    answer = input(t(ASK, budget=f"{budget:.2f}")).strip().lower()
    return answer in ("y", "yes", "e", "evet")


def add_commands(
    recipe_app: typer.Typer,
    root_option: Any,
    resolve_workspace: Callable[[Optional[Path]], Path],
) -> None:
    @recipe_app.command("list")
    def recipe_list_cmd(root: Optional[Path] = root_option) -> None:
        """List the recipes of this project and of your own."""
        console, workspace = Console(), resolve_workspace(root)
        found, broken = recipes.list_all(workspace)
        for item in found:
            origin = "" if item.own else f" [{t('project')}]"
            console.print(escape(f"{item.name}{origin}: {_plain(item.description)}"))
        for problem in broken:
            console.print(Text(f"! {said(problem)}", LOOK.warn))
        if not found and not broken:
            console.print(
                Text(
                    t("No recipes yet: put a file in .anka/recipes or your own folder."), LOOK.muted
                )
            )

    @recipe_app.command("check")
    def recipe_check_cmd(name: str, root: Optional[Path] = root_option) -> None:
        """Read a recipe and show its plan; nothing runs."""
        console, workspace = Console(), resolve_workspace(root)
        try:
            recipe = recipes.load(workspace, name)
            _check_agents(recipe, workspace)
        except RecipeError as exc:
            console.print(Text(said(exc), LOOK.warn))
            raise typer.Exit(code=1) from exc
        show_plan(console, recipe, None)
        console.print(Text(t("The recipe reads fine. Nothing ran."), LOOK.good))

    @recipe_app.command("run")
    def recipe_run_cmd(
        name: str,
        given: List[str] = typer.Option(  # noqa: B008
            [], "--input", "-i", help="An input as name=value; repeatable"
        ),
        yes: bool = typer.Option(False, "--yes", help="Go on without asking"),
        budget: float = typer.Option(5.0, "--budget", "-b", help="Max budget in USD for the run"),
        allow_untested: bool = typer.Option(
            False, "--allow-untested", help="Apply what no test checks"
        ),
        model: Optional[str] = typer.Option(None, "--model", "-m", help="Model ID"),
        root: Optional[Path] = root_option,
    ) -> None:
        """Carry out a recipe's steps from the start, after you say yes to the plan."""
        _run(name, given, yes, budget, model, allow_untested, root, resume=False)

    @recipe_app.command("continue")
    def recipe_continue_cmd(
        name: str,
        yes: bool = typer.Option(False, "--yes", help="Go on without asking"),
        budget: float = typer.Option(5.0, "--budget", "-b", help="Max budget in USD for the run"),
        allow_untested: bool = typer.Option(
            False, "--allow-untested", help="Apply what no test checks"
        ),
        model: Optional[str] = typer.Option(None, "--model", "-m", help="Model ID"),
        root: Optional[Path] = root_option,
    ) -> None:
        """Go on from the first step that is not done yet, after a stop or a restart."""
        _run(name, [], yes, budget, model, allow_untested, root, resume=True)

    def _run(
        name: str,
        given: List[str],
        yes: bool,
        budget: float,
        model: Optional[str],
        allow_untested: bool,
        root: Optional[Path],
        resume: bool,
    ) -> None:
        if budget <= 0:
            raise typer.BadParameter(t("Budget must be greater than zero"))
        console, workspace = Console(), resolve_workspace(root)
        try:
            recipe = recipes.load(workspace, name)
            if resume:
                progress = recipes.load_progress(workspace, name)
                if progress is None:
                    raise RecipeError(NOTHING_TO_CONTINUE, name=name)
                if progress.digest != recipe.digest:
                    console.print(Text(t(CHANGED), LOOK.warn))
                    progress.digest = recipe.digest
            else:
                progress = recipes.new_progress(recipe, recipes.inputs_of(recipe, given))
            specialists = _check_agents(recipe, workspace)
            show_plan(console, recipe, progress)
            if not yes and not _confirm(console, budget):
                raise typer.Exit(code=1)
            runner = make_runner(workspace, console, model, not allow_untested, specialists)
            report = asyncio.run(_go(console, workspace, recipe, progress, runner, budget))
        except RecipeError as exc:
            console.print(Text(said(exc), LOOK.warn))
            raise typer.Exit(code=1) from exc
        if report.finished:
            console.print(Text(t(DONE, name=recipe.name, total=len(recipe.steps)), LOOK.good))
            return
        stop = report.stop
        assert stop is not None
        why = t(
            WHY.get(stop.reason, "{why}"),
            tries=next((item.tries for item in recipe.steps if item.number == stop.number), 0),
            why=_reason(stop.reason),
        )
        console.print(
            Text(
                t(
                    STOPPED,
                    number=stop.number,
                    why=why,
                    done=len(progress.done),
                    total=len(recipe.steps),
                    name=name,
                ),
                LOOK.warn,
            )
        )
        if stop.output:
            console.print(escape(_plain(stop.output)[-1500:]))
        raise typer.Exit(code=1)
