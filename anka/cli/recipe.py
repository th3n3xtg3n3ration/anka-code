# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Recipes at the command line and in the console: list them, show the plan, run them, go on."""

from __future__ import annotations

import asyncio
import re
import sys
import tempfile
import unicodedata
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import typer
from rich.console import Console
from rich.markup import escape
from rich.text import Text

from anka.agent import Agent, recipes, trust
from anka.agent.policy import policy_from
from anka.agent.recipes import Outcome, Progress, Recipe, RecipeError, Report, Runner, Step
from anka.agent.specialists import SPECIALIST_TOOLS, Specialist
from anka.cli.config import ConfigManager
from anka.cli.credentials import CredentialManager
from anka.cli.language import t
from anka.cli.specs import make_ask
from anka.cli.ui.palette import LOOK
from anka.cli.ui.style import printable
from anka.company import shared
from anka.conversation.session import SessionManager
from anka.execution.autonomous import AutonomousExecutor
from anka.execution.checkpoint import CheckpointStore
from anka.execution.validation import WorkspaceValidator
from anka.gateway import AIGateway, TaskUsage
from anka.gateway import free as free_models
from anka.gateway.router import FREE_MODEL

NOTHING_TO_CONTINUE = "Nothing was run of {name} in this folder: run it first"
AGAIN_PLAN = (
    "Run again: steps {steps}. Their kept changes are taken back first; the others stay done."
)
NOTHING_AGAIN = "No step failed or changed since it was done: nothing to run again."
CHANGED = (
    "The recipe's text or its files changed since the last run; the steps done keep their results."  # noqa: E501
)
ASK = "Run it? A paid model may be used, up to {budget} USD in all. Type y to go on: "
ASK_FREE = "Run it? Type y to go on: "
REFUSED = "Nothing runs without a yes: answer in a terminal, or pass --yes."
STEP_ASK = "Step {number} ({title}) waits for your yes. Start it now? [y/N] "
AGAIN = "This recipe stopped with {done} steps done. Start again, or go on from the first step not done? Type s to start again, anything else goes on: "  # noqa: E501
STOPPED = "! Step {number} stopped: {why}. {done} of {total} steps are done; anka recipe continue {name} goes on."  # noqa: E501
WHY = {
    "budget": "the budget is used up",
    "check": "its check still fails after {tries} tries",
    "not applied": "its change was not kept",
}
DONE = "Recipe {name} is done: {total} steps."
DONE_OF = "{done} of {total} done"
START = "Step {number}: {title}"
START_NEXT = "Step {number}: {title}, try {attempt}"
RETRY = "Step {number}: the check failed; one more try."
KEPT = "Step {number}: its change could not be taken back, because the files changed meanwhile; it stays."  # noqa: E501
PLAN = "Recipe {name}: {description}"
LINE = "  {number}. {title}{kind}"
READER = " (agent: {agent})"
CHECK = "     check: {command}"
SAVE_ASK = "Save this recipe as {name} in .anka/recipes? Type y to save: "
NOT_SAVED = "Nothing was saved."
SAVED = "Saved {path}. Run it with: anka recipe run {name}"


def said(error: RecipeError) -> str:
    """A problem with a recipe in the console's language."""
    return t(error.text, **error.values)


def _plain(text: str) -> str:
    return printable(text).replace("\n", " ")


def _reason(text: str) -> str:
    """The first line of a reason, short; a model's sentence does not end with a second full stop."""
    first = _plain(text).strip().split("\n")[0][:160]
    return first.rstrip(".")


def make_gateway() -> AIGateway:
    """The gateway to the user's models; a function, so that a test can give a scripted one."""
    return AIGateway(credential_manager=CredentialManager())


def budget_of(workspace: Path) -> float:
    """The most a whole run may spend, as the configuration says."""
    return ConfigManager(workspace).load_config().budget.max_usd_per_task


def rules_of(workspace: Path) -> Dict[str, Any]:
    """What the user's settings forbid; an agent beside the main one is never allowed more."""
    config = ConfigManager(workspace).load_config()
    return {"policy": policy_from(config), "other_rules": config.instructions.others}


def money_matters(gateway: Any, model: str) -> bool:
    """Free and local models cost no money, so the question does not mention it."""
    if model == FREE_MODEL or free_models.source_of(model) is not None:
        return False
    return gateway.resolve_provider_for_model(model) != "ollama"


def recipe_money(gateway: Any, recipe: Recipe, model: str, workspace: Path) -> bool:
    """Whether any model the steps may run costs money: the console's, or a step agent's own."""
    if money_matters(gateway, model):
        return True
    agents = recipes.agents_for(workspace)
    return any(
        money_matters(gateway, agents[step.agent].model)
        for step in recipe.steps
        if step.reader and step.agent in agents and agents[step.agent].model
    )


def show_plan(console: Console, recipe: Recipe, progress: Optional[Progress]) -> None:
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


def check_agents(recipe: Recipe, workspace: Path) -> Dict[str, Specialist]:
    agents = recipes.agents_for(workspace)
    for step in recipe.steps:
        if step.reader and step.agent not in agents:
            raise RecipeError(NO_SUCH_AGENT, number=step.number, agent=step.agent)
    return agents


NO_SUCH_AGENT = "Step {number} names an agent that is not set up: {agent}"


def make_runner(
    workspace: Path,
    console: Console,
    model: Optional[str],
    require_tests: bool,
    agents: Dict[str, Specialist],
    gateway: Any = None,
) -> Runner:
    """Steps on the real engine: writers as an autonomous task on a copy, readers as a helper."""

    async def do(request: str, agent: str, budget: float, check: str) -> Outcome:
        if agent:
            return await _reader(workspace, model, gateway, agents[agent], request, budget)
        # The project's tests still decide where there are any; the check comes on top of them.
        executor = AutonomousExecutor(
            root_path=workspace,
            console=console,
            gateway=gateway,
            model_name=model,
            require_tests=require_tests and not check,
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
            again=outcome.status != "cancelled",
            files={path: recipes.hash_of(workspace, path) for path in outcome.files},
        )

    async def check(command: str) -> tuple:
        result = await WorkspaceValidator(workspace).condition_async(command, [])
        return result.met, result.output or result.reason

    def undo(checkpoint: str) -> None:
        CheckpointStore(workspace).undo(checkpoint)

    async def ask(step: Step) -> bool:
        if not _terminal():
            return False  # Nobody is there: the run stops at the step, and says so.
        question = t(STEP_ASK, number=step.number, title=step.title)
        answer = await asyncio.to_thread(input, question)
        return answer.strip().lower() in ("y", "yes", "e", "evet")

    return Runner(do=do, check=check, undo=undo, ask=ask)


async def _reader(
    workspace: Path,
    model: Optional[str],
    gateway: Any,
    specialist: Specialist,
    request: str,
    budget: float,
) -> Outcome:
    gateway = gateway or make_gateway()
    usage = TaskUsage()
    with tempfile.TemporaryDirectory(prefix="anka-recipe-") as folder:
        helper = Agent(
            gateway,
            workspace,
            session_manager=SessionManager(Path(folder) / "sessions"),
            checkpoints=CheckpointStore(workspace, Path(folder) / "checkpoints"),
            max_budget_usd=budget,
            **rules_of(workspace),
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


async def carry_out(
    console: Console,
    workspace: Path,
    recipe: Recipe,
    progress: Progress,
    budget: float,
    model: Optional[str] = None,
    require_tests: bool = True,
    gateway: Any = None,
    runner: Optional[Runner] = None,
    again: bool = False,
) -> Report:
    """Run the steps that are not done; the console and the command line both come here."""
    agents = check_agents(recipe, workspace)
    if runner is None:
        runner = make_runner(workspace, console, model, require_tests, agents, gateway)
    total = len(recipe.steps)

    shown = len(progress.done)

    def save(current: Progress) -> None:
        nonlocal shown
        recipes.save_progress(workspace, current)
        if len(current.done) > shown:
            shown = len(current.done)
            console.print(Text(f"  ✓ {shown}/{total}", LOOK.good))

    def announce(step: Step, status: str, attempt: int) -> None:
        if status == "start":
            line = t(
                START if attempt == 1 else START_NEXT,
                number=step.number,
                title=_plain(step.title),
                attempt=attempt,
            )
            console.print(Text(line, LOOK.muted))
        elif status == "kept":
            console.print(Text(t(KEPT, number=step.number), LOOK.warn))
        else:
            console.print(Text(t(RETRY, number=step.number), LOOK.warn))

    if again:
        try:
            recipes.again(recipe, progress, runner)
        except RecipeError:
            recipes.save_progress(workspace, progress)  # What was taken back stays taken back.
            raise
    recipes.save_progress(workspace, progress)
    return await recipes.run(recipe, progress, runner, budget, save, announce)


def report_outcome(console: Console, recipe: Recipe, progress: Progress, report: Report) -> None:
    if report.finished:
        # What the last step answered is what the recipe was run for.
        if answer := progress.done.get(recipe.steps[-1].number, "").strip():
            console.print(Text(f"\n{printable(answer)}\n"))
        console.print(Text(t(DONE, name=recipe.name, total=len(recipe.steps)), LOOK.good))
        return
    stop = report.stop
    assert stop is not None
    tries = next((item.tries for item in recipe.steps if item.number == stop.number), 0)
    why = t(WHY.get(stop.reason, "{why}"), tries=tries, why=_reason(stop.reason))
    console.print(
        Text(
            t(
                STOPPED,
                number=stop.number,
                why=why,
                done=len(progress.done),
                total=len(recipe.steps),
                name=recipe.name,
            ),
            LOOK.warn,
        )
    )
    if stop.output:
        console.print(escape(_plain(stop.output)[-1500:]))


def _terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _confirm(console: Console, budget: float, money: bool) -> bool:
    if not _terminal():
        console.print(Text(t(REFUSED), LOOK.warn))
        return False
    question = t(ASK, budget=f"{budget:.2f}") if money else t(ASK_FREE)
    return input(question).strip().lower() in ("y", "yes", "e", "evet")


def _start_again(console: Console, done: int, yes: bool) -> bool:
    """A stopped run with finished steps: start again, or go on. With --yes it starts again."""
    if yes:
        return True
    if not _terminal():
        console.print(Text(t(REFUSED), LOOK.warn))
        raise typer.Exit(code=1)
    return input(t(AGAIN, done=done)).strip().lower() in ("s", "b", "start", "baştan")


def _unfinished(recipe: Recipe, stored: Optional[Progress]) -> bool:
    return stored is not None and 0 < len(stored.done) < len(recipe.steps)


def _team_yes(console: Console, recipe: Recipe) -> None:
    """A team recipe's first run: its commands are shown, and only a typed yes runs it, even with --yes."""
    for line in recipes.team_lines(recipe):
        console.print(Text(printable(line)))
    if not _terminal():
        console.print(Text(t(REFUSED), LOOK.warn))
        raise typer.Exit(code=1)
    if input(t("Run this team recipe for the first time? (y/n) ")).strip().lower() not in (
        "y",
        "yes",
        "e",
        "evet",
    ):
        raise typer.Exit(code=1)
    shared.approve_recipe(recipe.name, recipe.digest)


def prepare(
    console: Console,
    workspace: Path,
    name: str,
    given: List[str],
    resume: bool,
    yes: bool,
) -> tuple:
    """The recipe and the progress to carry out: a fresh one, or the one kept on this computer."""
    recipe = recipes.load(workspace, name)
    if recipes.team_needs_yes(recipe):
        _team_yes(console, recipe)
    stored = recipes.load_progress(workspace, name)
    if resume:
        if stored is None:
            raise RecipeError(NOTHING_TO_CONTINUE, name=name)
        if stored.digest != recipe.digest or recipes.files_changed(workspace, stored):
            console.print(Text(t(CHANGED), LOOK.warn))
            stored.digest = recipe.digest
        return recipe, stored
    if _unfinished(recipe, stored) and not _start_again(console, len(stored.done), yes):
        if stored.digest != recipe.digest or recipes.files_changed(workspace, stored):
            console.print(Text(t(CHANGED), LOOK.warn))
            stored.digest = recipe.digest
        return recipe, stored
    return recipe, recipes.new_progress(recipe, recipes.inputs_of(recipe, given))


NEW_SYSTEM = """You write one recipe file for Anka Code. Answer with the file only: no comment, no code fence.
The head is lines `description: <one line>` and, if needed, `inputs: [a, b]`; then a blank line; then the steps.
Each step starts with `## N. Title` (N = 1, 2, 3 ...) and then key lines, each on its own line:
`agent: reader` for a step that only reads and changes nothing; `needs: N` for a step that waits for step N;
`check: <shell command>` for a step that changes files and passes only when the command succeeds;
`tries: 1` to `3`. Then a blank line and the task text. Use {name} for an input and {result of N} for the
result of step N. At most 12 steps. Never write these keys: model, provider, url, key, budget, allow,
tools, permission, sandbox, mode, effort.

Example:
description: Write tests for one module, then make them pass
inputs: [module]

## 1. Find the module and its tests
agent: reader

Find the module {module} and the tests that already cover it. Name the functions and the tests, with files and lines.

## 2. Write the missing tests
needs: 1
check: python -m pytest -q tests
tries: 3

Add tests for the public functions of {module} that no test covers yet. Make no change to the module itself.
{result of 1}
"""


def _file_only(text: str) -> str:
    """The model's answer without a code fence around it."""
    lines = text.strip().split("\n")
    if len(lines) > 2 and lines[0].startswith("```") and lines[-1].strip() == "```":
        lines = lines[1:-1]
    return "\n".join(lines).strip() + "\n"


async def write_recipe(ask: Callable[[str, str], Any], what: str, root: Path) -> tuple:
    """A recipe from words: the model writes the file; a file with an error gets one more try."""
    text, cost = await ask(NEW_SYSTEM, what)
    text = _file_only(text)
    try:
        recipe = recipes.parse(text, "new", own=False)
    except RecipeError as first:
        text, more = await ask(
            NEW_SYSTEM,
            f"{what}\n\nThe file you wrote has this error: {said(first)}\nWrite the whole file again, corrected.",
        )
        text, cost = _file_only(text), cost + more
        recipe = recipes.parse(text, "new", own=False)
    return _slug(recipe.description), text, cost


# Words that mean something else after /recipe.
RESERVED = ("list", "check", "continue", "new", "again")


def _slug(words: str) -> str:
    """A file name from the description: short, plain, never empty."""
    plain = unicodedata.normalize("NFKD", words.lower().replace("ı", "i"))
    plain = "".join(letter for letter in plain if not unicodedata.combining(letter))
    slug = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:40].strip("-")
    return slug if slug and slug not in RESERVED else "recipe"


def save_new(root: Path, name: str, text: str) -> tuple:
    """Write the recipe as .anka/recipes/NAME.md, never over a file that exists; trust it. Returns name, path."""
    folder = root / ".anka" / "recipes"
    folder.mkdir(parents=True, exist_ok=True)
    unique, number = name, 2
    while (folder / f"{unique}.md").exists():
        unique, number = f"{name}-{number}", number + 1
    path = folder / f"{unique}.md"
    with path.open("x", encoding="utf-8") as handle:
        handle.write(text)
    relative = path.relative_to(root).as_posix()
    trust.approve_new(root, relative)
    return unique, relative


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
                    t("No recipes yet: put a file in .anka/recipes or your own folder."),
                    LOOK.muted,
                )
            )

    @recipe_app.command("new")
    def recipe_new_cmd(
        words: List[str] = typer.Argument(None, help="What the recipe should do"),  # noqa: B008
        yes: bool = typer.Option(False, "--yes", help="Save without asking"),  # noqa: B008
        model: Optional[str] = typer.Option(None, "--model", "-m", help="Model ID"),  # noqa: B008
        root: Optional[Path] = root_option,
    ) -> None:
        """Write a recipe from words; it is saved to the project only after you say yes."""
        console, workspace = Console(), resolve_workspace(root)
        what = " ".join(words or []).strip()
        if not what:
            raise typer.BadParameter(t("Say what the recipe should do"))
        gateway = make_gateway()
        try:
            name, text, _cost = asyncio.run(
                write_recipe(make_ask(gateway, model or gateway.default_model()), what, workspace)
            )
        except RecipeError as exc:
            console.print(Text(said(exc), LOOK.warn))
            raise typer.Exit(code=1) from exc
        console.print(Text(printable(text), LOOK.muted))
        if not yes:
            if not _terminal():
                console.print(Text(t(REFUSED), LOOK.warn))
                raise typer.Exit(code=1)
            if input(t(SAVE_ASK, name=name)).strip().lower() not in ("y", "yes", "e", "evet"):
                console.print(Text(t(NOT_SAVED), LOOK.muted))
                return
        used, relative = save_new(workspace, name, text)
        console.print(Text(t(SAVED, path=relative, name=used), LOOK.good))

    @recipe_app.command("check")
    def recipe_check_cmd(name: str, root: Optional[Path] = root_option) -> None:
        """Read a recipe and show its plan; nothing runs."""
        console, workspace = Console(), resolve_workspace(root)
        try:
            recipe = recipes.load(workspace, name)
            check_agents(recipe, workspace)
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
        budget: Optional[float] = typer.Option(  # noqa: B008
            None, "--budget", "-b", help="Max budget in USD for the run"
        ),
        allow_untested: bool = typer.Option(  # noqa: B008
            False, "--allow-untested", help="Apply what no test checks"
        ),
        model: Optional[str] = typer.Option(None, "--model", "-m", help="Model ID"),  # noqa: B008
        root: Optional[Path] = root_option,
    ) -> None:
        """Carry out a recipe's steps after you say yes to the plan; a stopped run may go on."""
        _run(name, given, yes, budget, model, allow_untested, root, resume=False)

    @recipe_app.command("again")
    def recipe_again_cmd(
        name: str,
        yes: bool = typer.Option(False, "--yes", help="Go on without asking"),  # noqa: B008
        budget: Optional[float] = typer.Option(  # noqa: B008
            None, "--budget", "-b", help="Max budget in USD for the run"
        ),
        allow_untested: bool = typer.Option(  # noqa: B008
            False, "--allow-untested", help="Apply what no test checks"
        ),
        model: Optional[str] = typer.Option(None, "--model", "-m", help="Model ID"),  # noqa: B008
        root: Optional[Path] = root_option,
    ) -> None:
        """Run again the failed step and the steps after it or waiting for it; passed steps stay."""
        _run(name, [], yes, budget, model, allow_untested, root, resume=True, again=True)

    @recipe_app.command("continue")
    def recipe_continue_cmd(
        name: str,
        yes: bool = typer.Option(False, "--yes", help="Go on without asking"),  # noqa: B008
        budget: Optional[float] = typer.Option(  # noqa: B008
            None, "--budget", "-b", help="Max budget in USD for the run"
        ),
        allow_untested: bool = typer.Option(  # noqa: B008
            False, "--allow-untested", help="Apply what no test checks"
        ),
        model: Optional[str] = typer.Option(None, "--model", "-m", help="Model ID"),  # noqa: B008
        root: Optional[Path] = root_option,
    ) -> None:
        """Go on from the first step that is not done yet, after a stop or a restart."""
        _run(name, [], yes, budget, model, allow_untested, root, resume=True)

    def _run(
        name: str,
        given: List[str],
        yes: bool,
        budget: Optional[float],
        model: Optional[str],
        allow_untested: bool,
        root: Optional[Path],
        resume: bool,
        again: bool = False,
    ) -> None:
        console, workspace = Console(), resolve_workspace(root)
        try:
            limit = budget if budget is not None else budget_of(workspace)
            if limit <= 0:
                raise typer.BadParameter(t("Budget must be greater than zero"))
            recipe, progress = prepare(console, workspace, name, given, resume, yes)
            check_agents(recipe, workspace)
            show_plan(console, recipe, progress)
            if again:
                planned = recipes.plan_again(recipe, progress)
                if not planned:
                    console.print(Text(t(NOTHING_AGAIN), LOOK.good))
                    return
                console.print(Text(t(AGAIN_PLAN, steps=", ".join(planned)), LOOK.warn))
            gateway = make_gateway()
            shown = model or gateway.default_model()
            money = recipe_money(gateway, recipe, shown, workspace)
            if not yes and not _confirm(console, limit, money):
                raise typer.Exit(code=1)
            report = asyncio.run(
                carry_out(
                    console,
                    workspace,
                    recipe,
                    progress,
                    limit,
                    model=model,
                    require_tests=not allow_untested,
                    gateway=gateway,
                    again=again,
                )
            )
        except RecipeError as exc:
            console.print(Text(said(exc), LOOK.warn))
            raise typer.Exit(code=1) from exc
        report_outcome(console, recipe, progress, report)
        if not report.finished:
            raise typer.Exit(code=1)
