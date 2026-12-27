# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The /helper command of the console: the same helpers as `anka helper`, as turns of the chat.

Nothing runs without a yes. In a private conversation no helper is read or written.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, List, Optional

from rich.markup import escape
from rich.text import Text

from anka.agent.helper_bundle import export_text, install, read_bundle, write_new
from anka.agent.helpers import HelperError, HelperStore
from anka.cli import helper as cli
from anka.cli import helper_all
from anka.cli import recipe as recipe_cli
from anka.cli.language import t
from anka.cli.specs import make_ask
from anka.cli.ui.palette import LOOK
from anka.cli.ui.select import Option
from anka.cli.ui.style import printable

USAGE = "Use /helper, /helper NAME, /helper NAME <task>, /helper NAME later <task>, /helper NAME work, /helper NAME goal <sentence> or goal clear"  # noqa: E501
WHICH = "Which helper?"
MENU_LINE = "{name}: {text}"
ACTION = "What now?"
GIVE = "Give a task"
WORK = "Work on the open tasks"
FORGET = "Forget a note"
CLEAR = "Clear all it kept"
BACK = "Back"
ASK_TASK = "The task?"
ASK_NOTE = "The start of the note to strike?"
ASK_CLEAR = "Remove everything {name} kept about this project?"
AT_WORK = "{name} is working"
NOT_SAID = "Nothing was done."
ALL_USAGE = "Use /helper all WHAT, for one question to every helper, for example: /helper all what do you know about payments"  # noqa: E501
ALL_ASK = "Ask {count} helpers at once, read only: {names}. Each may spend up to {budget} USD, the budget split over them"  # noqa: E501
ALL_WORK = "{count} helpers are answering"
ALL_JOINT = "Joint answer"
ALL_OPEN = "Enter opens the first answer, a number another one. Esc closes."
NONE_YET = "No helpers yet. Make one with: /helper new what it is for"
NEW_SHOWN = "This is the helper. Anka saves it only after a yes."
FIND_USAGE = "Use /helper NAME find WORDS, for words the note must hold"
EXPORT_USAGE = "Say which helper: /helper NAME export FILE, for example /helper reviewer export reviewer.anka-helper.json"  # noqa: E501
IMPORT_USAGE = "Use /helper import FILE, then /helper import FILE yes to take it in"


async def command(shell: Any, argument: str) -> None:
    """One /helper line: a menu, a page, a task, work, a goal, or a note removed."""
    if shell.agent.private is not None:
        raise RuntimeError(t(cli.PRIVATE))
    words = argument.split()
    head = words[0] if words else ""
    if not words or head == "list":
        await _menu(shell)
    elif head == "new":
        await _new(shell, argument.strip()[len("new") :].strip())
    elif head.startswith(("/", "-")):
        raise RuntimeError(t(USAGE))
    elif head == "import":
        _import(shell, argument.split(None, 1)[1] if len(words) > 1 else "")
    elif head == "all":  # One question to every helper: /helper all WHAT.
        await _ask_all(shell, argument.split(None, 1)[1] if len(words) > 1 else "")
    elif len(words) > 1 and words[1] == "find":
        _find(shell, _name(shell, head), argument.split(None, 2)[2] if len(words) > 2 else "")
    elif len(words) == 3 and words[1] == "export":
        _export(shell, _name(shell, head), words[2])
    elif head == "export":  # Without a helper's name: say which one, then the usage.
        raise RuntimeError(t(EXPORT_USAGE))
    elif len(words) == 2 and words[1] == "page":  # The page alone: a question, no menu to answer.
        name = _name(shell, head)
        cli.show_page(shell.console, _store(shell, name), name, cli.head_of(shell.root_path, name))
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
            Option(name, t(MENU_LINE, name=name, text=last or description))
            for name, description, _open_count, last in rows
        ],
    )
    if choice:
        await _page(shell, choice)


def _find(shell: Any, name: str, words: str) -> None:
    """The notes of this helper that hold the words; nothing is asked of a model."""
    if not words.strip():
        raise RuntimeError(t(FIND_USAGE))
    found = cli.find_notes(_store(shell, name), words)
    if not found:
        shell.console.print(Text(t(cli.FOUND_NONE, name=name), LOOK.muted))
    for note in found:
        shell.console.print(escape(printable(f"  - {note}")))


def _export(shell: Any, name: str, path: str) -> None:
    try:
        write_new(Path(path), export_text(shell.root_path, name))
    except HelperError as error:
        raise RuntimeError(t(error.template, **error.values)) from error
    shell.console.print(Text(t(cli.EXPORTED, name=name, path=path), LOOK.good))


def _import(shell: Any, argument: str) -> None:
    """Show a moved helper's file first; it is taken in only when the line ends with yes."""
    words = argument.split()
    if not words:
        raise RuntimeError(t(IMPORT_USAGE))
    file = Path(words[0])
    try:
        bundle = read_bundle(cli.read_bundle_file(file))
    except HelperError as error:
        raise RuntimeError(t(error.template, **error.values)) from error
    cli.show_bundle(shell.console, bundle)
    if len(words) < 2 or words[1].lower() not in ("yes", "y", "evet"):
        shell.console.print(Text(t(cli.IMPORT_CONFIRM, file=str(file)), LOOK.muted))
        return
    try:
        unique, path = install(shell.root_path, bundle)
    except HelperError as error:
        raise RuntimeError(t(error.template, **error.values)) from error
    shell.console.print(Text(t(cli.TAKEN, name=unique, path=str(path)), LOOK.good))


async def _page(shell: Any, name: str) -> None:
    cli.show_page(shell.console, _store(shell, name), name, cli.head_of(shell.root_path, name))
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
    await _confirmed_runs(shell, name, text.strip())


async def _work(shell: Any, name: str) -> None:
    store = _store(shell, name)
    store.recover()
    if store.next_open() is None:
        shell.console.print(Text(t(cli.NO_OPEN, name=name), LOOK.muted))
        return
    await _confirmed_runs(shell, name, None)


@asynccontextmanager
async def _told(shell: Any, name: str) -> AsyncIterator[List[Any]]:
    """Tell the user's hooks that a helper starts and ends. Done means that each result put
    into the list is done: a task that failed or never began does not raise."""
    hooks = shell.agent.toolbox.hooks
    await hooks.helper(shell.root_path, "helper_start", name)
    ended: List[Any] = []
    try:
        yield ended
    finally:
        done = bool(ended) and all(result.state == "done" for result in ended)
        status = "done" if done else "failed"
        await hooks.helper(shell.root_path, "helper_end", name, status)


async def _ask_all(shell: Any, question: str) -> None:
    """Ask one yes, then the question to every helper, read only; then the answers, folded."""
    names = [name for name, *_rest in cli.listing(shell.root_path)]
    if not question.strip():
        raise RuntimeError(t(ALL_USAGE))
    if not names:
        shell.console.print(Text(t(cli.NONE_YET), LOOK.muted))
        return
    budget = recipe_cli.budget_of(shell.root_path)
    each = helper_all.share(budget, len(names))
    shown = t(ALL_ASK, count=len(names), names=", ".join(names), budget=f"{each:.2f}")
    if not await shell._confirmed(shown):
        shell.console.print(Text(t(NOT_SAID), LOOK.muted))
        return
    sink: List[helper_all.Answer] = []
    try:
        with shell._beside(t(ALL_WORK, count=len(names))):
            await helper_all.ask_all(
                shell.root_path, names, question, shell.gateway, shell._model_name(), budget, sink
            )
    finally:  # Also when Esc stops them: what was answered stays on the screen.
        answers = sorted(sink, key=lambda answer: names.index(answer.name))
        for answer in answers:
            shell.console.print(Text(answer.name, "bold"))
            shell.console.print(Text(f"  {helper_all.line(answer)}", LOOK.muted), overflow="fold")
    joint = await helper_all.joint(shell.gateway, shell._model_name(), question, answers)
    if joint:
        shell.console.print(Text(t(ALL_JOINT), "bold"))
        shell.console.print(Text(joint), overflow="fold")
    await _open_answers(shell, answers)


async def _open_answers(shell: Any, answers: List[helper_all.Answer]) -> None:
    """Enter opens the first answer, a number another one; Esc closes."""
    options = [
        Option(str(index), f"{index + 1}. {answer.name}", key=str(index + 1))
        for index, answer in enumerate(answers)
    ]
    options.append(Option("close", t("Close"), key="c"))
    while options:
        choice = await shell.screen.choose_async(t(ALL_OPEN), options, options[0].value)
        if not choice or choice == "close":
            return
        answer = answers[int(choice)]
        shell.console.print(
            Text(f"{answer.name}: {answer.text or t('(no answer)')}"), overflow="fold"
        )


async def _confirmed_runs(shell: Any, name: str, given: Optional[str]) -> None:
    """Add the given task and work on it, or work on every open task; one yes first."""
    specialist = cli.find(shell.root_path, name)
    store = _store(shell, name)
    model = shell._model_name()
    budget = recipe_cli.budget_of(shell.root_path)
    shown = t("helper {name}", name=name)
    if recipe_cli.money_matters(shell.gateway, specialist.model or model):
        shown = t("helper {name}, up to {budget} USD in all", name=name, budget=f"{budget:.2f}")
    if not await shell._confirmed(shown):
        shell.console.print(Text(t(NOT_SAID), LOOK.muted))
        return
    if given is None:
        async with _told(shell, name) as ended:
            with shell._beside(t(AT_WORK, name=name)):
                results = await cli.work_open(
                    shell.root_path, specialist, store, shell.gateway, model, budget
                )
                ended += results
    else:
        try:
            task = cli.add_task(store, given)
        except HelperError as error:
            raise RuntimeError(t(error.template, **error.values)) from error
        async with _told(shell, name) as ended:
            with shell._beside(t(AT_WORK, name=name)):
                results = [
                    await cli.work_one(
                        shell.root_path, specialist, store, shell.gateway, model, budget, task
                    )
                ]
                ended += results
    for result in results:
        shell._count(0, result.cost)
        cli.say_result(shell.console, result)


async def _new(shell: Any, what: str) -> None:
    if not what:
        raise RuntimeError(t(cli.SAY_WHAT))
    ask = make_ask(shell.gateway, shell._model_name())
    try:
        with shell._beside(t("Writing")):
            name, text = await cli.write_helper(ask, what)
    except HelperError as error:
        raise RuntimeError(t(error.template, **error.values)) from error
    shell.console.print(Text(t(NEW_SHOWN), LOOK.muted))
    shell.console.print(Text(printable(text)))  # All of it: it steers the helper from now on.
    if not await shell._confirmed(t(cli.SAVE_QUESTION, name=name)):
        shell.console.print(Text(t(cli.NOT_SAVED), LOOK.muted))
        return
    path = cli.save_new(name, text)
    shell.console.print(Text(t(cli.SAVED, path=str(path), name=name), LOOK.good))


async def _goal(shell: Any, name: str, rest: str) -> None:
    text = (rest or "").strip()
    store = _store(shell, name)
    if text == "clear":
        store.clear_goal()
        shell.console.print(Text(t(cli.GOAL_CLEARED, name=name), LOOK.good))
        return
    if not text:
        current = store.goal()
        if current is None:
            raise RuntimeError(t(cli.PAGE_NO_GOAL))
        shell.console.print(Text(t(cli.PAGE_GOAL, text=current["text"]), LOOK.muted))
        return
    try:
        store.set_goal(text)
    except HelperError as error:
        raise RuntimeError(t(error.template, **error.values)) from error
    specialist = cli.find(shell.root_path, name)
    model = shell._model_name()
    budget = recipe_cli.budget_of(shell.root_path)
    # The question names money only when the model that really runs costs some.
    shown = t("helper {name}, goal", name=name)
    if recipe_cli.money_matters(shell.gateway, specialist.model or model):
        shown = t("helper {name}, goal, up to {budget} USD", name=name, budget=f"{budget:.2f}")
    if not await shell._confirmed(shown):
        shell.console.print(Text(t(NOT_SAID), LOOK.muted))
        return
    async with _told(shell, name) as ended:
        with shell._beside(t(AT_WORK, name=name)):
            results, ending = await cli.pursue(
                shell.root_path,
                specialist,
                store,
                shell.gateway,
                model,
                budget,
                say=lambda line: shell.console.print(Text(line, LOOK.muted)),
            )
            ended += results
    shell._count(0, sum(result.cost for result in results))
    for line in cli.goal_summary(results, ending):
        shell.console.print(Text(printable(line)))
