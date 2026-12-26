# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The /helper command of the console: the same helpers as `anka helper`, as turns of the chat.

Nothing runs without a yes. In a private conversation no helper is read or written.
"""

from __future__ import annotations

from typing import Any, List, Optional

from rich.text import Text

from anka.agent.helpers import HelperError, HelperStore
from anka.cli import helper as cli
from anka.cli import recipe as recipe_cli
from anka.cli.language import t
from anka.cli.ui.palette import LOOK
from anka.cli.ui.select import Option
from anka.cli.ui.style import printable

USAGE = "Use /helper, /helper NAME, /helper NAME <task>, /helper NAME later <task>, /helper NAME work, /helper NAME goal <sentence> [-- command]"  # noqa: E501
WHICH = "Which helper?"
ACTION = "What now?"
GIVE = "Give a task"
WORK = "Work on the open tasks"
FORGET = "Forget a note"
CLEAR = "Clear all it kept"
BACK = "Back"
ASK_TASK = "The task?"
ASK_NOTE = "The start of the note to strike?"
ASK_CLEAR = "Remove everything {name} kept about this project?"
NOT_SAID = "Nothing was done."
NONE_YET = cli.NONE_YET
NO_NEW = "Writing a helper from words is not in this version yet."
GOAL_SPLIT = " -- "


async def command(shell: Any, argument: str) -> None:
    """One /helper line: a menu, a page, a task, work, a goal, or a note removed."""
    if shell.agent.private is not None:
        raise RuntimeError(t(cli.PRIVATE))
    words = argument.split()
    head = words[0] if words else ""
    if not words or head == "list":
        await _menu(shell)
    elif head == "new":
        raise RuntimeError(t(NO_NEW))
    elif head.startswith(("/", "-")):
        raise RuntimeError(t(USAGE))
    elif len(words) == 1:
        await _page(shell, _name(shell, head))
    elif words[1] == "later":
        name = _name(shell, head)
        text = argument.split(None, 2)[2] if len(words) > 2 else ""
        _add_only(shell, name, text)
    elif words[1] == "work" and len(words) == 2:
        await _work(shell, _name(shell, head))
    elif words[1] == "goal":
        await _goal(shell, _name(shell, head), argument.split(None, 2)[2] if len(words) > 2 else "")
    else:
        await _give_now(shell, _name(shell, head), argument.split(None, 1)[1])


def _name(shell: Any, name: str) -> str:
    try:
        return cli.find(shell.root_path, name).name
    except HelperError as error:
        raise RuntimeError(t(error.template, **error.values)) from error


def _store(shell: Any, name: str) -> HelperStore:
    return cli.store_of(shell.root_path, name)


async def _menu(shell: Any) -> None:
    rows = cli.listing(shell.root_path)
    if not rows:
        shell.console.print(Text(t(NONE_YET), LOOK.muted))
        return
    choice = await shell.screen.choose_async(
        t(WHICH),
        [
            Option(name, f"{name}: {open_count} open")
            for name, _description, open_count, _last in rows
        ],
    )
    if choice:
        await _page(shell, choice)


async def _page(shell: Any, name: str) -> None:
    cli.show_page(shell.console, _store(shell, name), name)
    choice = await shell.screen.choose_async(
        t(ACTION),
        [
            Option("give", t(GIVE), key="g"),
            Option("work", t(WORK), key="w"),
            Option("forget", t(FORGET), key="f"),
            Option("clear", t(CLEAR), key="c"),
            Option("back", t(BACK), key="b"),
        ],
    )
    if choice == "give":
        text = (await shell.screen.ask_reason(t(ASK_TASK))).strip()
        if text:
            await _give_now(shell, name, text)
    elif choice == "work":
        await _work(shell, name)
    elif choice == "forget":
        start = (await shell.screen.ask_reason(t(ASK_NOTE))).strip()
        if start:
            try:
                text = _store(shell, name).strike_note(start)
            except HelperError as error:
                raise RuntimeError(t(error.template, **error.values)) from error
            shell.console.print(Text(t(cli.FORGOT, text=printable(text)), LOOK.good))
    elif choice == "clear":
        if await shell._confirmed(t(ASK_CLEAR, name=name)):
            _store(shell, name).remove_all()
            shell.console.print(Text(t(cli.CLEARED, name=name), LOOK.good))


def _add_only(shell: Any, name: str, text: str) -> None:
    if not text.strip():
        raise RuntimeError(t("Say what the task is"))
    try:
        task = cli.add_task(_store(shell, name), text.strip())
    except HelperError as error:
        raise RuntimeError(t(error.template, **error.values)) from error
    shell.console.print(Text(t("Task {number} is open.", number=task["id"]), LOOK.good))


async def _give_now(shell: Any, name: str, text: str) -> None:
    if not text.strip():
        raise RuntimeError(t("Say what the task is"))
    store = _store(shell, name)
    try:
        task = cli.add_task(store, text.strip())
    except HelperError as error:
        raise RuntimeError(t(error.template, **error.values)) from error
    await _confirmed_runs(shell, name, [task])


async def _work(shell: Any, name: str) -> None:
    store = _store(shell, name)
    store.recover()
    if store.next_open() is None:
        shell.console.print(Text(t(cli.NO_OPEN, name=name), LOOK.muted))
        return
    await _confirmed_runs(shell, name, None)


async def _confirmed_runs(shell: Any, name: str, given: Optional[List[Any]]) -> None:
    """Work on the given task, or on every open task, after one yes that names the budget."""
    specialist = cli.find(shell.root_path, name)
    store = _store(shell, name)
    model = shell._model_name()
    budget = recipe_cli.budget_of(shell.root_path)
    shown = t("helper {name}", name=name)
    if recipe_cli.money_matters(shell.gateway, model):
        shown = t("helper {name}, up to {budget} USD in all", name=name, budget=f"{budget:.2f}")
    if not await shell._confirmed(shown):
        shell.console.print(Text(t(NOT_SAID), LOOK.muted))
        return
    if given is None:
        results = await cli.work_open(
            shell.root_path, specialist, store, shell.gateway, model, budget
        )
    else:
        results = [
            await cli.work_one(
                shell.root_path, specialist, store, shell.gateway, model, budget, given[0]
            )
        ]
    for result in results:
        cli.say_result(shell.console, result)


async def _goal(shell: Any, name: str, rest: str) -> None:
    goal_text, _, goal_command = (rest or "").partition(GOAL_SPLIT)
    store = _store(shell, name)
    try:
        if not goal_text.strip():
            current = store.goal()
            if current is None:
                raise RuntimeError(t(cli.PAGE_NO_GOAL))
            shell.console.print(Text(t(cli.PAGE_GOAL, text=current["text"]), LOOK.muted))
            return
        store.set_goal(goal_text, goal_command.strip())
    except HelperError as error:
        raise RuntimeError(t(error.template, **error.values)) from error
    specialist = cli.find(shell.root_path, name)
    model = shell._model_name()
    budget = recipe_cli.budget_of(shell.root_path)
    if not await shell._confirmed(
        t("helper {name}, goal, up to {budget} USD", name=name, budget=f"{budget:.2f}")
    ):  # noqa: E501
        shell.console.print(Text(t(NOT_SAID), LOOK.muted))
        return
    answer = await cli.pursue(
        shell.root_path,
        specialist,
        store,
        shell.gateway,
        model,
        budget,
        say=lambda line: shell.console.print(Text(line, LOOK.muted)),
    )
    shell.console.print(Text(printable(answer)))
