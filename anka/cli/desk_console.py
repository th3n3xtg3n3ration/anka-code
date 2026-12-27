# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The desktop in the console: "let Anka use Notes", "/desk press New in Notes", "/desk stop".

The user names the program once (one yes); Anka brings it to the front, waits until the user's own
typing has rested, and then acts step by step. Each question is answered once: a yes to one
question does not answer the next. A mouse click asks in the rules of desk.py itself.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any, Tuple

from anka.agent import desk, desk_mac, desk_pointer
from anka.cli.language import t

IN = re.compile(r"\s+in\s+(?P<program>.+)$", re.IGNORECASE)
CLICK = re.compile(r"^(?P<x>\d+)\s+(?P<y>\d+)$")
KEYS = ("Enter", "Tab", "Escape", "Space", "Backspace", "ArrowUp", "ArrowDown")


def _session(shell: Any) -> desk.Desk:
    """The desktop run of this console; made on first use, and only where the system allows it."""
    existing = getattr(shell, "_desk", None)
    if existing is not None:
        return existing
    why = desk_mac.available()
    if why:
        raise RuntimeError(why)
    run = desk.Desk(
        backend=desk_mac.MacDesk(), ask=_refuse, pictures=True
    )  # The console's look is the person's own.
    # Anka's pointer is shown when the helper can be started; otherwise one line says it is not.
    hand = desk_pointer.Pointer(reduced=desk_pointer.reduced_motion())
    if hand.start():
        run.hand = hand
    elif hand.note:
        shell.console.print(hand.note)
    shell._desk = run
    # The model's tool use_program is offered only once a program is allowed; see tools.can_desk.
    shell.agent.toolbox.desk_run = run
    return run


def _refuse(_question: str) -> bool:
    """What is asked when nobody has answered: no."""
    return False


def _answer_once(run: desk.Desk, answer: bool) -> None:
    """The user's answer goes to the next question only; after it, every question is refused again."""

    def once(_question: str) -> bool:
        run.ask = _refuse
        return answer

    run.ask = once


async def _yes(shell: Any, run: desk.Desk, question: str) -> None:
    _answer_once(run, bool(await shell._yes(question)))


def _point(what: str) -> Tuple[float, float]:
    found = CLICK.match(what)
    assert found is not None
    return float(found.group("x")), float(found.group("y"))


# What the model is told before the request of a run started from one sentence.
# The model reads this in English, as it reads every instruction of the app.
RUN_HINT = (
    "The user let Anka use {program} with the mouse and keys while they watch. Use use_program on it "
    "for this request. End with one line saying what was done."
)


async def start(shell: Any, program: str, request: str) -> str:
    """ "open PROGRAM and REQUEST" in one sentence: one yes for the program, then the request goes on.

    The program comes to the front and the run starts once the user's typing has rested; the text
    returned is what the model gets as the request, with the hint of the run in front of it.
    """
    why = desk.refusal(program)
    if why:
        raise RuntimeError(why)
    run = _session(shell)
    await _yes(
        shell,
        run,
        t(
            "Let Anka use {program} with the mouse and keys, while you watch, for: {request}?",
            program=program,
            request=request,
        ),
    )
    run.allow(program)  # Its id is read and checked here too; one that cannot be read is refused.
    await asyncio.to_thread(run.begin, program)
    await asyncio.to_thread(run.wait_rest)
    shell.console.print(t("Anka may use {program} while you watch.", program=program))
    return RUN_HINT.format(program=program) + "\n\n" + request


async def command(shell: Any, argument: str) -> None:
    """One /desk line: use a program, look, press, type, press a key, click, status, or stop."""
    text = " ".join(argument.split()).rstrip("?.! ")
    if text in ("stop", "dur", "stop it"):
        run = getattr(shell, "_desk", None)
        if run is not None:
            run.close()  # Nothing more is pressed, and the pictures are deleted.
            shell._desk = None
            shell.agent.toolbox.desk_run = None
        shell.console.print(t("Anka stopped using the desktop."))
        return
    if text in ("", "status"):
        run = getattr(shell, "_desk", None)
        names = sorted(run.granted) if run is not None else []
        shell.console.print(
            t("Programs Anka may use: {names}", names=", ".join(names))
            if names
            else t("Anka uses no program of the desktop yet. Say: let Anka use PROGRAM.")
        )
        return
    verb, _, rest = text.partition(" ")
    if verb == "use":
        program = rest.strip()
        # A program that is never used is refused before anyone is asked about it.
        why = desk.refusal(program)
        if why:
            raise RuntimeError(why)
        run = _session(shell)
        await _yes(
            shell,
            run,
            t("Let Anka use {program} with the mouse and keys, while you watch?", program=program),
        )
        run.allow(program)
        # The program comes to the front; the run starts once the user's own typing has rested.
        await asyncio.to_thread(run.begin, program)
        await asyncio.to_thread(run.wait_rest)
        shell.console.print(t("Anka may use {program} while you watch.", program=program))
        return
    found = IN.search(rest)
    if not found:
        raise RuntimeError(t("Name the program: /desk press NAME in PROGRAM."))
    program, what = found.group("program").strip(), rest[: found.start()].strip()
    run = _session(shell)
    if verb == "look":
        path = await asyncio.to_thread(run.look, program)
        shell.console.print(t("A picture of {program}: {path}", program=program, path=path))
    elif verb == "press":
        await asyncio.to_thread(run.press, program, what)
        shell.console.print(t("Pressed {name} in {program}.", name=what, program=program))
    elif verb == "type":
        await asyncio.to_thread(run.type_text, program, what)
        shell.console.print(t("Typed the text in {program}.", program=program))
    elif verb == "key" and what in KEYS:
        await asyncio.to_thread(run.key, program, what)
        shell.console.print(t("Pressed {name} in {program}.", name=what, program=program))
    elif verb == "click" and CLICK.match(what):
        x, y = _point(what)
        await asyncio.to_thread(run.click, program, x, y)
        shell.console.print(t("Clicked in {program}.", program=program))
    else:
        raise RuntimeError(
            t(
                "Say it as: /desk press NAME in PROGRAM, /desk type TEXT in PROGRAM, /desk click X Y in PROGRAM."
            )
        )
