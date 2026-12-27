# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Helpers at the command line and in the console: list them, show a page, give tasks, work.

The console and `anka helper` share the functions here; only the asking and printing differ.
A run of a helper is one agent that reads and searches like a specialist, with the helper's
own two tools. Only the user starts a run, and each run stays within the budget of the project.
"""

from __future__ import annotations

import asyncio
import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import typer
from rich.console import Console
from rich.markup import escape
from rich.text import Text

from anka.agent import Agent, specialists
from anka.agent.helper_bundle import (
    MAX_BUNDLE_BYTES,
    NOT_A_FILE,
    TOO_BIG,
    Bundle,
    export_text,
    free_name,
    install,
    place_new,
    read_bundle,
    write_new,
)
from anka.agent.helpers import (
    HelperError,
    HelperRun,
    HelperStore,
    instructions_with_notes,
)
from anka.agent.specialists import (
    SPECIALIST_TOOLS,
    Specialist,
    find_specialists,
    grant,
)
from anka.cli import recipe as recipe_cli
from anka.cli.language import t
from anka.cli.specs import make_ask
from anka.cli.ui.palette import LOOK
from anka.cli.ui.style import printable
from anka.conversation.session import SessionManager
from anka.execution.checkpoint import CheckpointStore
from anka.gateway import TaskUsage
from anka.workspace import config_root

MAX_ROUNDS = 5
DEFAULT_ROUNDS = 5
NO_HELPER = "There is no helper named {name}. A helper is an agent you describe in a file, such as .anka/agents/{name}.md"  # noqa: E501
NONE_YET = "No helpers yet. Make one with: anka helper new what it is for"
LINE = "{name}: {open} open, last result: {last}"
PAGE_GOAL = "Goal: {text}"
PAGE_NO_GOAL = "No goal set. /helper NAME goal <sentence> sets one."
PAGE_OPEN = "Open tasks"
PAGE_DONE = "Last results"
PAGE_NOTES = "Notes it wrote; they may be out of date"
PAGE_JOB = "Job: {text}"
PAGE_SKILLS = "Tools it may use: {text}"
PAGE_COST = "Cost so far: {cost} USD"
PAGE_NONE = "(none)"
ASK_RUN = "Run {name}? A paid model may be used, up to {budget} USD in all. Type y to go on: "
ASK_RUN_FREE = "Run {name}? Type y to go on: "
REFUSED = "Nothing runs without a yes: answer in a terminal, or pass --yes."
NO_OPEN = "No task is open for {name}."
ROUND = "Round {number} of {limit} for the goal."
GOAL_DONE = "No next step is left: the goal is done."
GOAL_FAILED = "A round failed, so the goal stops here."
GOAL_LIMIT = "The goal stops after {limit} rounds. The next steps stay open for you."
GOAL_CLEARED = "The goal of {name} is cleared."
FOLLOW_HINT = "\n\nIf more is needed, name the next step as follow_up in the task tool."
# Sent once more when a run ends in plain text: the task call is the form the answer must take.
FORM_AGAIN = (
    "Your answer did not come as a call of the task tool. Call the task tool now, once, with the "
    "result in a few words. Do not answer in plain text."
)
PRIVATE = "Helpers keep notes on this computer; a private conversation keeps none. /new ends it."
CLEARED = "Everything {name} kept about this project is removed."
CLEAR_ASK = "Remove everything {name} kept about this project? Type y to remove: "
NOT_CLEARED = "Nothing was removed."
FORGOT = "Struck: {text}"
TASK_DONE_LINE = "Task {number} is done: {result}"
TASK_FAILED_LINE = "Task {number} failed: {result}"
SHORT_CHARS = 100
NOT_STARTED = "Task {number} was not started: the budget is used up."
NO_GOAL = "There is no goal to work toward. Set one with goal <sentence>."
FOUND_NONE = "No note of {name} has all of those words"
IMPORT_CONFIRM = "Take it in with: /helper import {file} yes"
EXPORTED = "Written {path}: {name} with its file, notes, goal and open tasks. Move that file, nothing else."
IMPORT_HEAD = "A helper moved here: {name}. Its file, shown in full:"
IMPORT_COUNT = "It keeps notes: {notes}, and open tasks: {tasks}, for this project."
ASK_TAKE = (
    "Take in {name}? It keeps notes: {notes}, and open tasks: {tasks}, here. Type y to take it in: "
)
NOT_TAKEN = "Nothing was taken in."
TAKEN = "Taken in as {name}. Its file is {path}; /helper {name} shows its page."


@dataclass
class Result:
    """What one task run left: its state and the answer shown to the user."""

    number: int
    state: str
    text: str
    cost: float = 0.0


def find(root: Path, name: str) -> Specialist:
    """The helper of this name; a HelperError with the reason when there is none."""
    found = find_specialists(root)
    key = name.strip().lower()
    if key not in found:
        raise HelperError(NO_HELPER, name=name)
    return found[key]


def store_of(root: Path, name: str) -> HelperStore:
    return HelperStore(root, name)


def listing(root: Path) -> List[Tuple[str, str, int, str]]:
    """Each helper with its open tasks and last result, as (name, description, open, last)."""
    rows = []
    for name, item in find_specialists(root).items():
        store = store_of(root, name)
        open_count = sum(1 for task in store.tasks() if task["state"] == "open")
        rows.append((name, item.description, open_count, store.last_result()))
    return rows


# "doing" is a word for the store; people read that it runs.
SHOWN_STATE = {"open": "open", "doing": "running", "done": "done", "failed": "failed"}


def head_of(root: Path, name: str) -> List[str]:
    """The first lines of a helper's page: its job, and the tools and servers its file names.

    The tools are what the file asks for within the helper's kind; what it gets depends on the
    agent that starts it at that moment.
    """
    found = find_specialists(root).get(name.strip().lower())
    if found is None:
        return []
    lines = [t(PAGE_JOB, text=found.description)]
    tools = list(found.tools or SPECIALIST_TOOLS)
    shown = [tool for tool in tools if tool in SPECIALIST_TOOLS] + [
        f"server {server}" for server in found.servers
    ]
    lines.append(t(PAGE_SKILLS, text=", ".join(shown) or t(PAGE_NONE)))
    return lines


def page(store: HelperStore, head: Sequence[str] = ()) -> List[str]:
    """The lines of a helper's page: job and tools, goal, open tasks, last results, notes, cost."""
    lines: List[str] = list(head)
    goal = store.goal()
    if goal:
        lines.append(t(PAGE_GOAL, text=goal["text"]))
    else:
        lines.append(t(PAGE_NO_GOAL))
    tasks = store.tasks()
    lines.append(t(PAGE_OPEN))
    open_tasks = [task for task in tasks if task["state"] in ("open", "doing")]
    lines += [
        f"  {task['id']}. [{t(SHOWN_STATE[task['state']])}] {task['text']}" for task in open_tasks
    ]
    if not open_tasks:
        lines.append(f"  {t(PAGE_NONE)}")
    lines.append(t(PAGE_DONE))
    finished = [task for task in tasks if task["state"] in ("done", "failed")][-5:]
    lines += [
        f"  {task['id']}. [{t(SHOWN_STATE[task['state']])}] {task['result']}" for task in finished
    ]
    if not finished:
        lines.append(f"  {t(PAGE_NONE)}")
    lines.append(t(PAGE_NOTES))
    lines += [f"  - {note}" for note in store.notes()] or [f"  {t(PAGE_NONE)}"]
    lines.append(t(PAGE_COST, cost=f"{store.total_cost():.4f}"))
    return lines


def add_task(store: HelperStore, text: str) -> Dict[str, Any]:
    return store.add_task(text)


NEW_SYSTEM = (
    "Write one agent file in Markdown. It starts with a head between two lines of ---: name (one "
    "word in small letters, digits or dashes), then description (one sentence). After the head "
    "come the instructions for the agent in a few short lines. The agent reads and searches the "
    "project and changes nothing. Answer with the file only, no code fence."
)
NAME_BAD = "The file has no usable name and description: write it again"
SAY_WHAT = "Say what the helper is for"
SAVE_ASK = "Save the helper {name} in your own agents folder? Type y to save: "
SAVE_QUESTION = "Save the helper {name} in your own agents folder?"
NOT_SAVED = "Nothing was saved."
SAVED = "Saved {path}. /helper {name} gives it a task."
MODEL_MORE = (
    "{what}\n\nThe file you wrote has this problem: {why}. Write the whole file again, corrected."
)


def _checked(text: str) -> Tuple[str, str]:
    """The name and the file, if the file parses as an agent; HelperError otherwise."""
    with tempfile.TemporaryDirectory(prefix="anka-helper-new-") as folder:
        path = Path(folder) / "agent.md"
        path.write_text(text, encoding="utf-8")
        parsed = specialists._load(path, with_model=False)
    if parsed is None:
        raise HelperError(NAME_BAD)
    return parsed.name, text


async def write_helper(ask: Any, what: str) -> Tuple[str, str]:
    """A helper's file from words. The model gets one more try with the problem named; if its
    head is still broken, the file gets a head made from the user's own words. Nothing is saved
    before the user says yes, so the shown file is what counts."""
    text, _cost = await ask(NEW_SYSTEM, what)
    try:
        return _checked(_file_only(text))
    except HelperError as first:
        text, _cost = await ask(NEW_SYSTEM, MODEL_MORE.format(what=what, why=first.template))
    try:
        return _checked(_file_only(text))
    except HelperError:
        body = _without_head(_file_only(text))
        words = " ".join(what.split())
        # JSON text is valid YAML, so a colon in the user's words cannot break the head.
        head = f"---\nname: {_name_of(words)}\ndescription: {json.dumps(words[:200])}\n---\n"
        return _checked(head + body + "\n")


def _without_head(text: str) -> str:
    """The model's text without the broken head it may have started with."""
    lines = text.strip().split("\n")
    while lines and (
        lines[0].strip() == "---" or lines[0].lower().startswith(("name:", "description:"))
    ):
        lines.pop(0)
    return "\n".join(lines).strip()


def _name_of(words: str) -> str:
    """A short name from the user's words: small letters, digits and dashes."""
    plain = re.sub(r"[^a-z0-9]+", "-", words.lower()).strip("-")
    return "-".join(plain.split("-")[:4])[:40].strip("-") or "helper"


def save_new(name: str, text: str) -> Path:
    """Keep the helper in the user's own agents folder, never over a file; return its path.

    A name already taken gets a number, in the file's name and in its head, so that it is found.
    """
    folder = config_root() / "agents"
    unique = free_name(folder, name)
    if unique != name:
        text = text.replace(f"name: {name}\n", f"name: {unique}\n", 1)
    return place_new(folder, unique, text)


def _file_only(text: str) -> str:
    """The model's answer without a code fence around it."""
    lines = text.strip().split("\n")
    if len(lines) > 2 and lines[0].startswith("```") and lines[-1].strip() == "```":
        lines = lines[1:-1]
    return "\n".join(lines).strip() + "\n"


async def run_task(
    root: Path,
    specialist: Specialist,
    store: HelperStore,
    gateway: Any,
    model: str,
    budget: float,
    task: Dict[str, Any],
    hint: str = "",
) -> Result:
    """Work on one open task with the helper's agent; the task ends done, failed or open again."""
    number = task["id"]
    store.set_state(number, "doing")
    run = HelperRun(store, number)
    usage = TaskUsage()
    try:
        return await _run_once(
            root, specialist, store, gateway, model, budget, task, hint, usage, run
        )
    finally:
        store.add_cost(number, usage.cost_usd)


async def _run_once(
    root: Path,
    specialist: Specialist,
    store: HelperStore,
    gateway: Any,
    model: str,
    budget: float,
    task: Dict[str, Any],
    hint: str,
    usage: TaskUsage,
    run: HelperRun,
) -> Result:
    number = task["id"]
    try:
        with tempfile.TemporaryDirectory(prefix="anka-helper-") as folder:
            agent = Agent(
                gateway,
                root,
                session_manager=SessionManager(Path(folder) / "sessions"),
                checkpoints=CheckpointStore(root, Path(folder) / "checkpoints"),
                max_budget_usd=budget,
                **recipe_cli.rules_of(root),
            )
            # No agent of a session stands behind a command-line run: no servers are granted here.
            agent.toolbox.only = grant(specialist, SPECIALIST_TOOLS, [])[0]
            agent.toolbox.helper = run
            goal = store.goal()
            agent.instructions = instructions_with_notes(
                specialist.instructions, store.notes(), goal["text"] if goal else ""
            )
            agent.effort = specialist.effort or agent.effort
            # The file's own model, else the user's model for the kind of step it names.
            chosen = specialist.model or (
                gateway.role_model(specialist.kind) if specialist.kind else ""
            )
            chosen = chosen or model
            try:
                found = await agent.run(
                    task["text"] + hint,
                    model=chosen,
                    mode="research",
                    into=usage,
                )
                if run.finished is None and found.status == "done":
                    # A plain answer does not fit the form: the model gets the error once more.
                    found = await agent.run(FORM_AGAIN, model=chosen, mode="research", into=usage)
            finally:
                agent.toolbox.close()
    except RuntimeError as exc:  # The budget or a provider stopped the run: the task failed.
        store.set_state(number, "failed", str(exc))
        return Result(number, "failed", str(exc), usage.cost_usd)
    except BaseException:  # Esc, a cancel or a crash: the task waits for the next start.
        store.set_state(number, "open")
        raise
    answer = found.text or "(no answer)"
    if run.finished is None:  # No task call: the answer is the result, counted as done.
        store.set_state(number, "done", answer)
        return Result(number, "done", answer, usage.cost_usd)
    return Result(number, run.finished["state"], run.finished["result"], usage.cost_usd)


async def work_one(
    root: Path,
    specialist: Specialist,
    store: HelperStore,
    gateway: Any,
    model: str,
    budget: float,
    task: Dict[str, Any],
) -> Result:
    """Work on the task that was just given; the budget is the project's, as for every run."""
    store.recover()
    if budget <= 0:
        return Result(task["id"], "open", t(NOT_STARTED, number=task["id"]))
    return await run_task(root, specialist, store, gateway, model, budget, task)


async def work_open(
    root: Path,
    specialist: Specialist,
    store: HelperStore,
    gateway: Any,
    model: str,
    budget: float,
    only_first: bool = False,
) -> List[Result]:
    """Do the tasks open when the user said yes, one after the other, sharing the budget.

    Follow-ups that the runs add wait for the user: they are not taken here, so a helper that
    always adds one cannot keep this going.
    """
    results: List[Result] = []
    spent = 0.0
    store.recover()
    asked = {task["id"] for task in store.tasks() if task["state"] == "open"}
    while True:
        task = next(
            (item for item in store.tasks() if item["id"] in asked and item["state"] == "open"),
            None,
        )
        if task is None:
            break
        left = budget - spent
        if left <= 0:
            results.append(Result(task["id"], "open", t(NOT_STARTED, number=task["id"])))
            break
        result = await run_task(root, specialist, store, gateway, model, left, task)
        spent += result.cost
        results.append(result)
        if only_first:
            break
    return results


async def pursue(
    root: Path,
    specialist: Specialist,
    store: HelperStore,
    gateway: Any,
    model: str,
    budget: float,
    say: Any = None,
) -> Tuple[List[Result], str]:
    """Work toward the goal. Round 1 works on the goal itself and may name the next step as a
    follow-up; each later round works on a follow-up added since this run began. It ends when
    none is left, when a round failed, or after MAX_ROUNDS rounds. Returns the rounds and why."""
    goal = store.goal()
    if goal is None:
        raise HelperError(NO_GOAL)
    store.recover()
    start = max([task["id"] for task in store.tasks()] + [0])
    task = store.add_task(goal["text"])
    results: List[Result] = []
    spent = 0.0
    for number in range(1, MAX_ROUNDS + 1):
        if say:
            say(t(ROUND, number=number, limit=MAX_ROUNDS))
        left = budget - spent
        if left <= 0:
            results.append(Result(task["id"], "open", t(NOT_STARTED, number=task["id"])))
            return results, t(NOT_STARTED, number=task["id"])
        result = await run_task(root, specialist, store, gateway, model, left, task, FOLLOW_HINT)
        spent += result.cost
        results.append(result)
        if result.state == "failed":
            return results, t(GOAL_FAILED)
        pending = [item for item in store.tasks() if item["state"] == "open" and item["id"] > start]
        if not pending:
            return results, t(GOAL_DONE)
        if number == MAX_ROUNDS:
            return results, t(GOAL_LIMIT, limit=MAX_ROUNDS)
        task = pending[0]
    return results, t(GOAL_LIMIT, limit=MAX_ROUNDS)  # Not reached: the loop returns first.


def goal_summary(results: List[Result], ending: str) -> List[str]:
    """Each round in one short line, the last one whole, then why the goal stopped."""
    lines = []
    for index, result in enumerate(results):
        last = index == len(results) - 1
        text = " ".join(result.text.split())
        if not last and len(text) > SHORT_CHARS:
            text = text[: SHORT_CHARS - 1] + "…"
        lines.append(_round_line(result.number, result.state, printable(text)))
    lines.append(ending)
    return lines


def _round_line(number: int, state: str, text: str) -> str:
    if state == "done":
        return t(TASK_DONE_LINE, number=number, result=text)
    if state == "failed":
        return t(TASK_FAILED_LINE, number=number, result=text)
    return t(NOT_STARTED, number=number)


def say_result(console: Console, result: Result) -> None:
    shown = _round_line(result.number, result.state, printable(result.text))
    style = LOOK.good if result.state == "done" else LOOK.warn
    console.print(Text(shown, style))


def show_page(console: Console, store: HelperStore, name: str, head: Sequence[str] = ()) -> None:
    console.print(Text(f"{name}", LOOK.muted))
    for line in page(store, head):
        console.print(escape(printable(line)))


def add_commands(
    helper_app: typer.Typer,
    root_option: Any,
    resolve_workspace: Any,
) -> None:
    @helper_app.command("list")
    def helper_list_cmd(root: Optional[Path] = root_option) -> None:
        """List your helpers with their open tasks and last results."""
        console, workspace = Console(), resolve_workspace(root)
        rows = listing(workspace)
        if not rows:
            console.print(Text(t(NONE_YET), LOOK.muted))
        for name, _description, open_count, last in rows:
            console.print(escape(t(LINE, name=name, open=open_count, last=last or "-")))

    @helper_app.command("show")
    def helper_show_cmd(name: str, root: Optional[Path] = root_option) -> None:
        """Show a helper's page: goal, open tasks, last results and notes."""
        console, workspace = Console(), resolve_workspace(root)
        try:
            find(workspace, name)
        except HelperError as exc:
            console.print(Text(t(exc.template, **exc.values), LOOK.warn))
            raise typer.Exit(code=1) from exc
        show_page(console, store_of(workspace, name.lower()), name, head_of(workspace, name))

    @helper_app.command("task")
    def helper_task_cmd(
        name: str,
        words: List[str] = typer.Argument(None, help="The task"),  # noqa: B008
        later: bool = typer.Option(False, "--later", help="Only add it; do not work now"),  # noqa: B008
        yes: bool = typer.Option(False, "--yes", help="Work without asking"),  # noqa: B008
        model: Optional[str] = typer.Option(None, "--model", "-m", help="Model ID"),  # noqa: B008
        root: Optional[Path] = root_option,
    ) -> None:
        """Give a helper a task; it works on it now unless --later is given."""
        console, workspace = Console(), resolve_workspace(root)
        text = " ".join(words or []).strip()
        if not text:
            raise typer.BadParameter(t("Say what the task is"))
        try:
            specialist = find(workspace, name)
            store = store_of(workspace, specialist.name)
            if later:
                task = add_task(store, text)
                console.print(Text(t("Task {number} is open.", number=task["id"]), LOOK.good))
                return
            gateway = recipe_cli.make_gateway()
            used = model or gateway.default_model()
            if not yes:
                _ask(console, specialist.name, workspace, gateway, specialist.model or used)
            task = add_task(store, text)
            results = [
                asyncio.run(
                    work_one(
                        workspace,
                        specialist,
                        store,
                        gateway,
                        used,
                        recipe_cli.budget_of(workspace),
                        task,
                    )
                )
            ]
        except HelperError as exc:
            console.print(Text(t(exc.template, **exc.values), LOOK.warn))
            raise typer.Exit(code=1) from exc
        for result in results:
            say_result(console, result)

    @helper_app.command("work")
    def helper_work_cmd(
        name: str,
        yes: bool = typer.Option(False, "--yes", help="Work without asking"),  # noqa: B008
        model: Optional[str] = typer.Option(None, "--model", "-m", help="Model ID"),  # noqa: B008
        root: Optional[Path] = root_option,
    ) -> None:
        """Do the open tasks of a helper, one by one, within the project's budget."""
        console, workspace = Console(), resolve_workspace(root)
        try:
            specialist = find(workspace, name)
            store = store_of(workspace, specialist.name)
            gateway = recipe_cli.make_gateway()
            used = model or gateway.default_model()
            store.recover()  # A task an earlier stop left in progress is open again.
            if store.next_open() is None:
                console.print(Text(t(NO_OPEN, name=name), LOOK.muted))
                return
            if not yes:
                _ask(console, specialist.name, workspace, gateway, specialist.model or used)
            results = asyncio.run(
                work_open(
                    workspace, specialist, store, gateway, used, recipe_cli.budget_of(workspace)
                )
            )
        except HelperError as exc:
            console.print(Text(t(exc.template, **exc.values), LOOK.warn))
            raise typer.Exit(code=1) from exc
        for result in results:
            say_result(console, result)

    @helper_app.command("goal")
    def helper_goal_cmd(
        name: str,
        words: List[str] = typer.Argument(None, help="What the helper is for, in one sentence"),  # noqa: B008,E501
        clear: bool = typer.Option(False, "--clear", help="Remove the goal"),  # noqa: B008
        yes: bool = typer.Option(False, "--yes", help="Work without asking"),  # noqa: B008
        model: Optional[str] = typer.Option(None, "--model", "-m", help="Model ID"),  # noqa: B008
        root: Optional[Path] = root_option,
    ) -> None:
        """Set a helper's goal and work toward it: round 1 is the goal, then its follow-ups."""
        console, workspace = Console(), resolve_workspace(root)
        try:
            specialist = find(workspace, name)
            store = store_of(workspace, specialist.name)
            sentence = " ".join(words or []).strip()
            if clear:
                store.clear_goal()
                console.print(Text(t(GOAL_CLEARED, name=specialist.name), LOOK.good))
                return
            if not sentence:
                goal = store.goal()
                console.print(Text(t(PAGE_GOAL, text=goal["text"]) if goal else t(PAGE_NO_GOAL)))
                return
            store.set_goal(sentence)
            gateway = recipe_cli.make_gateway()
            used = model or gateway.default_model()
            # The model that really runs: the helper's own, if its file names one.
            if not yes:
                _ask(console, specialist.name, workspace, gateway, specialist.model or used)
            results, ending = asyncio.run(
                pursue(
                    workspace,
                    specialist,
                    store,
                    gateway,
                    used,
                    recipe_cli.budget_of(workspace),
                    say=lambda line: console.print(Text(line, LOOK.muted)),
                )
            )
        except HelperError as exc:
            console.print(Text(t(exc.template, **exc.values), LOOK.warn))
            raise typer.Exit(code=1) from exc
        for line in goal_summary(results, ending):
            console.print(Text(printable(line)))

    @helper_app.command("find")
    def helper_find_cmd(
        name: str,
        words: List[str] = typer.Argument(None, help="Words the note must hold"),  # noqa: B008
        root: Optional[Path] = root_option,
    ) -> None:
        """Search one helper's own notes for words; no model is asked."""
        console, workspace = Console(), resolve_workspace(root)
        try:
            found = find_notes(
                store_of(workspace, find(workspace, name).name), " ".join(words or [])
            )
        except HelperError as exc:
            console.print(Text(t(exc.template, **exc.values), LOOK.warn))
            raise typer.Exit(code=1) from exc
        if not found:
            console.print(Text(t(FOUND_NONE, name=name), LOOK.muted))
        for note in found:
            console.print(escape(printable(f"  - {note}")))

    @helper_app.command("forget")
    def helper_forget_cmd(
        name: str,
        words: List[str] = typer.Argument(None, help="The start of the note"),  # noqa: B008
        root: Optional[Path] = root_option,
    ) -> None:
        """Strike one of a helper's notes."""
        console, workspace = Console(), resolve_workspace(root)
        try:
            text = store_of(workspace, find(workspace, name).name).strike_note(
                " ".join(words or [])
            )
        except HelperError as exc:
            console.print(Text(t(exc.template, **exc.values), LOOK.warn))
            raise typer.Exit(code=1) from exc
        console.print(Text(t(FORGOT, text=text), LOOK.good))

    @helper_app.command("new")
    def helper_new_cmd(
        words: List[str] = typer.Argument(None, help="What the helper is for"),  # noqa: B008
        yes: bool = typer.Option(False, "--yes", help="Save without asking"),  # noqa: B008
        model: Optional[str] = typer.Option(None, "--model", "-m", help="Model ID"),  # noqa: B008
    ) -> None:
        """Write a helper from words; it is saved to your own agents folder after a yes."""
        console = Console()
        what = " ".join(words or []).strip()
        if not what:
            raise typer.BadParameter(t(SAY_WHAT))
        gateway = recipe_cli.make_gateway()
        try:
            name, text = asyncio.run(
                write_helper(make_ask(gateway, model or gateway.default_model()), what)
            )
        except HelperError as exc:
            console.print(Text(t(exc.template, **exc.values), LOOK.warn))
            raise typer.Exit(code=1) from exc
        console.print(Text(printable(text), LOOK.muted))
        if not yes:
            if not recipe_cli._terminal():
                console.print(Text(t(REFUSED), LOOK.warn))
                raise typer.Exit(code=1)
            if input(t(SAVE_ASK, name=name)).strip().lower() not in ("y", "yes", "e", "evet"):
                console.print(Text(t(NOT_SAVED), LOOK.muted))
                return
        path = save_new(name, text)
        console.print(Text(t(SAVED, path=str(path), name=name), LOOK.good))

    @helper_app.command("clear")
    def helper_clear_cmd(
        name: str,
        yes: bool = typer.Option(False, "--yes", help="Remove without asking"),  # noqa: B008
        root: Optional[Path] = root_option,
    ) -> None:
        """Remove everything a helper kept about this project."""
        console, workspace = Console(), resolve_workspace(root)
        store = store_of(workspace, name.strip().lower())
        if not yes:
            if not recipe_cli._terminal():
                console.print(Text(t(REFUSED), LOOK.warn))
                raise typer.Exit(code=1)
            if input(t(CLEAR_ASK, name=name)).strip().lower() not in ("y", "yes", "e", "evet"):
                console.print(Text(t(NOT_CLEARED), LOOK.muted))
                return
        store.remove_all()
        console.print(Text(t(CLEARED, name=name), LOOK.good))

    @helper_app.command("export")
    def helper_export_cmd(
        name: str,
        file: Path = typer.Argument(..., help="A new file to write"),  # noqa: B008
        root: Optional[Path] = root_option,
    ) -> None:
        """Write a helper with its notes, goal and open tasks to one file, to move it elsewhere."""
        console, workspace = Console(), resolve_workspace(root)
        try:
            write_new(file, export_text(workspace, name))
        except HelperError as exc:
            console.print(Text(t(exc.template, **exc.values), LOOK.warn))
            raise typer.Exit(code=1) from exc
        console.print(Text(t(EXPORTED, name=name, path=str(file)), LOOK.good))

    @helper_app.command("import")
    def helper_import_cmd(
        file: Path = typer.Argument(..., help="A file that helper export wrote"),  # noqa: B008
        yes: bool = typer.Option(False, "--yes", help="Take it in without asking"),  # noqa: B008
        root: Optional[Path] = root_option,
    ) -> None:
        """Take in a helper that was moved here. Its file is shown first; nothing runs."""
        console, workspace = Console(), resolve_workspace(root)
        try:
            bundle = read_bundle(read_bundle_file(file))
        except HelperError as exc:
            console.print(Text(t(exc.template, **exc.values), LOOK.warn))
            raise typer.Exit(code=1) from exc
        show_bundle(console, bundle)
        if not yes:
            if not recipe_cli._terminal():
                console.print(Text(t(REFUSED), LOOK.warn))
                raise typer.Exit(code=1)
            asked = t(ASK_TAKE, name=bundle.name, notes=len(bundle.notes), tasks=len(bundle.tasks))
            if input(asked).strip().lower() not in ("y", "yes", "e", "evet"):
                console.print(Text(t(NOT_TAKEN), LOOK.muted))
                return
        try:
            unique, path = install(workspace, bundle)
        except HelperError as exc:
            console.print(Text(t(exc.template, **exc.values), LOOK.warn))
            raise typer.Exit(code=1) from exc
        console.print(Text(t(TAKEN, name=unique, path=str(path)), LOOK.good))


def find_notes(store: HelperStore, words: str) -> List[str]:
    """The notes of one helper that hold every word asked for, ignoring capitals; no model asked."""
    wanted = [word.casefold() for word in words.split()]
    if not wanted:
        return []
    return [note for note in store.notes() if all(word in note.casefold() for word in wanted)]


def read_bundle_file(file: Path) -> str:
    """The text of a moved helper; a link or an oversized file is refused before it is read."""
    if file.is_symlink() or not file.is_file():
        raise HelperError(NOT_A_FILE)
    if file.stat().st_size > MAX_BUNDLE_BYTES:
        raise HelperError(TOO_BIG, limit=MAX_BUNDLE_BYTES)
    try:
        return file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise HelperError(NOT_A_FILE) from exc


def show_bundle(console: Console, bundle: Bundle) -> None:
    """What the file holds, before anything is kept: the agent file in full, then its parts."""
    console.print(Text(t(IMPORT_HEAD, name=bundle.name), LOOK.muted))
    console.print(Text(printable(bundle.agent), LOOK.muted))
    if bundle.goal:
        console.print(escape(printable(t(PAGE_GOAL, text=bundle.goal))))
    console.print(
        escape(printable(t(IMPORT_COUNT, notes=len(bundle.notes), tasks=len(bundle.tasks))))
    )


def _ask(console: Console, name: str, root: Path, gateway: Any, model: str) -> None:
    """Ask before a paid run, the same way a recipe run asks; without a terminal, refuse."""
    if not recipe_cli._terminal():
        console.print(Text(t(REFUSED), LOOK.warn))
        raise typer.Exit(code=1)
    if recipe_cli.money_matters(gateway, model):
        budget = recipe_cli.budget_of(root)
        answer = input(t(ASK_RUN, name=name, budget=f"{budget:.2f}"))
    else:
        answer = input(t(ASK_RUN_FREE, name=name))
    if answer.strip().lower() not in ("y", "yes", "e", "evet"):
        raise typer.Exit(code=0)
