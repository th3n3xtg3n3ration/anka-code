# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/crew: the helpers of this project work on one aim as a crew, after one yes.

One line is shown for each exchange while they work; /crew show prints the whole last run again.
Crew members only read: a change they see is for the user to take, as with /helper all.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, List, Tuple

from rich.text import Text

from anka.agent import crew as rules
from anka.agent.helpers import HelperError
from anka.cli import crew_run
from anka.cli import helper as cli
from anka.cli import recipe as recipe_cli
from anka.cli.config.manager import ConfigManager
from anka.cli.language import t
from anka.cli.specs import make_ask
from anka.cli.ui.palette import LOOK
from anka.cli.ui.select import Option
from anka.cli.ui.style import printable

SHOW_WORDS = ("show", "göster")
LINE_CHARS = 120
USAGE = "Say what the crew is for: /crew WHAT, for example /crew find the bugs in the payment code"
NO_CREW = "No crew here yet. Make one of two for this: one writes, one reads the change?"
ONE_MORE = "The crew has one helper, {name}. Make one more for this: one that reads the change?"
PLAN_TWO = "The writer proposes the change the aim asks for; the reader reads it and says what is wrong. Neither changes a file: you take the change."
PLAN_ONE = (
    "The reader reads the change and says what is wrong. It changes no file: you take the change."
)
WRITER_WHAT = (
    "a helper that proposes the change the crew's aim asks for in this project; it changes no file"
)
READER_WHAT = "a helper that reads the change and says what is wrong; it changes no file"
MADE = "Made for this conversation: {names}. They are removed when the console closes."
# Helpers the user agreed to make here; they go when the console closes.
_MADE: List[Tuple[str, Path]] = []
ASK = (
    "work as a crew: {names}. At most {rounds} rounds, {questions} questions each, "
    "{budget} USD in all, {minutes} minutes"
)
WORK = "The crew works: {count} members"
NOTHING = "No crew has worked in this project yet."
REASONS = {
    "done": "The crew is done.",
    "rounds": "The crew stopped at its last round; questions still open were not answered.",
    "budget": "The crew stopped: its money is used up.",
    "time": "The crew stopped: its time is up.",
    "stopped": "The crew was stopped by you.",
}
ASKED = "{who} asks {to}: {text}"
ANSWERED = "{who} answers {to}: {text}"
REFUSED = "{who} does not ask {to}: {text}"
DONE = "{who} is done: {text}"
FAILED = "{who} failed: {text}"
RESULTS = "Results"
NO_RESULT = "(no result)"


def line(turn: crew_run.Turn) -> str:
    """The one line of an exchange, as the console shows it: short, and in the user's language."""
    text = " ".join(turn.text.split())
    if len(text) > LINE_CHARS:
        text = text[: LINE_CHARS - 1] + "…"
    templates = {
        "ask": ASKED,
        "answer": ANSWERED,
        "refused": REFUSED,
        "done": DONE,
        "failed": FAILED,
    }
    return printable(t(templates[turn.kind], who=turn.who, to=turn.to, text=text))


async def command(shell: Any, argument: str) -> None:
    word = " ".join(argument.split())
    if word.lower() in SHOW_WORDS:
        _show(shell)
        return
    if not word:
        shell.console.print(Text(t(USAGE), LOOK.muted))
        return
    await _start(shell, word)


def _members(root: Any) -> List[str]:
    return [name for name, *_rest in cli.listing(root)][: rules.MAX_MEMBERS]


async def _offer(shell: Any, have: List[str]) -> bool:
    """Ask once whether the missing helpers are made for this conversation; True when they are."""
    question = t(ONE_MORE, name=have[0]) if have else t(NO_CREW)
    plan = t(PLAN_ONE) if have else t(PLAN_TWO)
    while True:
        choice = await shell.screen.choose_async(
            printable(question),
            [
                Option("", t("No"), key="n"),
                Option("show", t("Show them"), key="s"),
                Option("yes", t("Yes"), key="y"),
            ],
            "",
        )
        if choice != "show":
            break
        shell.console.print(Text(plan, LOOK.muted))
    if choice != "yes":
        shell.console.print(Text(t("Nothing was done."), LOOK.muted))
        return False
    ask = make_ask(shell.gateway, shell._model_name())
    whats = [READER_WHAT] if have else [WRITER_WHAT, READER_WHAT]
    made: List[str] = []
    for what in whats:
        try:
            name, text = await cli.write_helper(ask, what)
        except HelperError as error:
            shell.console.print(Text(t(error.template, **error.values), LOOK.muted))
            return False
        role = "writer" if what == WRITER_WHAT else "reader"  # Named by its part, not by its words.
        text = text.replace(f"name: {name}\n", f"name: {role}\n", 1)
        path = cli.save_new(role, text)
        _MADE.append((path.stem, path))
        made.append(path.stem)
    shell.console.print(Text(t(MADE, names=", ".join(made)), LOOK.good))
    return True


def drop_made() -> None:
    """Remove the helpers made for a crew; called when the console closes."""
    for _name, path in _MADE:
        try:
            path.unlink()
        except OSError:
            pass
    _MADE.clear()


def limits_of(root: Any, budget: float) -> rules.Limits:
    settings = ConfigManager(root).load_config().agents
    return rules.Limits(
        rounds=settings.crew_rounds,
        questions=settings.crew_questions,
        seconds=settings.crew_minutes * 60.0,
        budget=min(settings.crew_budget, budget),
    )


async def _start(shell: Any, aim: str) -> None:
    root = shell.root_path
    names = _members(root)
    made = False
    if len(names) < 2:
        if not await _offer(shell, names):
            return
        names, made = _members(root), True
        if len(names) < 2:
            return
    limits = limits_of(root, recipe_cli.budget_of(root))
    shown = t(
        ASK,
        names=", ".join(names),
        rounds=limits.rounds,
        questions=limits.questions,
        budget=f"{limits.budget:.2f}",
        minutes=int(limits.seconds // 60),
    )
    if made:  # The yes to making the helpers is the yes to the work.
        shell.console.print(Text(shown, LOOK.muted))
    elif not await shell._confirmed(shown):  # The console says that nothing was done.
        return
    sink = crew_run.Outcome()

    def tell(turn: crew_run.Turn) -> None:
        shell.console.print(Text(f"  {line(turn)}", LOOK.muted), overflow="fold")

    try:
        with shell._beside(t(WORK, count=len(names))):
            try:
                await asyncio.wait_for(
                    crew_run.run(
                        root, names, aim, shell.gateway, shell._model_name(), limits, sink, tell
                    ),
                    limits.seconds,
                )
            except asyncio.TimeoutError:
                sink.reason = "time"
    finally:  # Also when Esc stops it: what was said stays on the screen and in the file.
        _report(shell, sink)
        try:
            crew_run.save(crew_run.transcript_path(root), sink)
        except OSError:
            shell.console.print(Text(t("The crew's transcript could not be saved."), LOOK.muted))


def _report(shell: Any, sink: crew_run.Outcome) -> None:
    if not sink.members:
        return
    shell.console.print(Text(t(RESULTS), "bold"))
    for name in sink.members:
        shell.console.print(Text(name, "bold"))
        shell.console.print(
            Text(f"  {sink.results.get(name) or t(NO_RESULT)}", LOOK.muted), overflow="fold"
        )
    shell.console.print(Text(t(REASONS.get(sink.reason, REASONS["stopped"])), LOOK.muted))


def _show(shell: Any) -> None:
    data = crew_run.load(crew_run.transcript_path(shell.root_path))
    if not data:
        shell.console.print(Text(t(NOTHING), LOOK.muted))
        return
    sink = crew_run.Outcome(
        aim=str(data.get("aim", "")),
        members=list(data.get("members", [])),
        turns=[crew_run.Turn(**turn) for turn in data.get("turns", [])],
        results=dict(data.get("results", {})),
        reason=str(data.get("reason", "")),
        spent=float(data.get("spent", 0.0)),
    )
    for turn in sink.turns:
        shell.console.print(Text(f"  {line(turn)}", LOOK.muted), overflow="fold")
    _report(shell, sink)
