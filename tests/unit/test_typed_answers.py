# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A key at a question answers only when nothing more is typed; what is typed is text.

The clock and the half-second timer are controlled here, so no test waits.
"""

import asyncio
from io import StringIO

import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.console import Console

from anka.cli.ui import select
from anka.cli.ui.composer import ComposerState
from anka.cli.ui.screen import Screen
from anka.cli.ui.select import MenuView, Option


class Clock:
    def __init__(self):
        self.now = 100.0
        self.timers = []

    def later(self, seconds, action):
        timer = Timer(self.now + seconds, action)
        self.timers.append(timer)
        return timer

    def advance(self, seconds):
        self.now += seconds
        for timer in list(self.timers):
            if timer.due <= self.now and not timer.cancelled:
                self.timers.remove(timer)
                timer.action()

    def fire(self):
        """Run every timer still waiting, as if the half second had passed."""
        self.advance(1.0)


class Timer:
    def __init__(self, due, action):
        self.due, self.action, self.cancelled = due, action, False

    def cancel(self):
        self.cancelled = True


@pytest.fixture
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.setattr(select, "_later", fake.later)
    return fake


YES = Option("yes", "Yes", key="y")
NO = Option("no", "No, stop here", key="n")
WHY = Option("why", "No, and say why", key="w", takes_text=True)
ALWAYS = Option("always", "Yes, and stop asking about edits", "⇧Tab", key="a", widens=True)


def menu_with(clock, options, answers):
    return MenuView("Edit cart.py?", options, answers.append, redraw=lambda: None)


def type_text(menu, text, clock):
    for char in text:
        menu._press(char)


def test_a_widening_key_only_moves_the_highlight(clock):
    answers = []
    menu = menu_with(clock, [YES, ALWAYS, NO], answers)
    menu._press("a")
    clock.fire()
    assert answers == []
    assert menu.shown[menu.index].value == "always"
    menu._enter()
    assert answers == ["always"]


def test_a_lone_yes_answers_after_the_half_second(clock):
    answers = []
    menu = menu_with(clock, [YES, NO], answers)
    menu._press("y")
    assert answers == []
    clock.advance(select.HOLD_SECONDS)
    assert answers == ["yes"]


def test_a_quick_yes_is_text_not_an_answer(clock):
    answers = []
    menu = menu_with(clock, [YES, NO], answers)
    type_text(menu, "yes", clock)
    clock.fire()
    assert answers == []
    assert menu.text == "yes"


def test_a_key_followed_within_the_hold_becomes_text(clock):
    answers = []
    menu = menu_with(clock, [YES, NO], answers)
    menu._press("y")
    clock.advance(0.3)
    menu._press("e")
    clock.advance(1.0)
    assert answers == [] and menu.text == "ye"


def test_a_key_that_a_busy_computer_brings_late_gives_no_answer(clock):
    answers = []
    menu = menu_with(clock, [YES, NO], answers)
    menu._press("y")
    clock.now += 5  # The timer is due, but had no chance to run before the next key.
    menu._press("e")
    clock.fire()
    assert answers == [] and menu.text == "ye"


def test_a_paste_is_text(clock):
    answers = []
    menu = menu_with(clock, [YES, NO], answers)
    menu._press("y")
    menu._paste("es, do it")
    clock.fire()
    assert answers == [] and menu.text == "yes, do it"


def test_a_question_typed_in_turkish_reaches_the_reason(clock):
    answers = []
    menu = menu_with(clock, [YES, NO, WHY], answers)
    sentence = "Bu değişikliği neden yaptın?"
    type_text(menu, sentence, clock)
    clock.fire()
    assert answers == []
    menu._enter()
    assert answers == ["why"]
    assert menu.reply == sentence


def test_text_typed_at_a_menu_without_a_reason_is_kept_not_answered(clock):
    answers = []
    menu = menu_with(clock, [YES, NO], answers)
    type_text(menu, "ne oldu", clock)
    menu._enter()
    assert answers == [None]
    assert menu.kept == "ne oldu" and menu.reply == ""


def test_escape_goes_back_to_the_choices_then_cancels(clock):
    answers = []
    menu = menu_with(clock, [YES, NO, WHY], answers)
    type_text(menu, "neden", clock)
    menu._escape()
    assert menu.text == "" and answers == []
    menu._escape()
    assert answers == [None]


def test_backspace_removes_text_and_a_held_key(clock):
    answers = []
    menu = menu_with(clock, [YES, NO], answers)
    type_text(menu, "yex", clock)
    menu._erase()
    assert menu.text == "ye"
    menu._erase()
    menu._erase()
    assert menu.text == ""
    menu._press("n")
    menu._erase()  # The held key is taken back before it answers.
    clock.fire()
    assert answers == []


def test_a_turkish_letter_is_text_and_never_a_key(clock):
    answers = []
    menu = menu_with(clock, [YES, NO], answers)
    menu._press("ı")
    clock.fire()
    assert answers == [] and menu.text == "ı"


async def until(true):
    """Wait for what a key does, however slow the machine is."""
    while not true():
        await asyncio.sleep(0.01)


async def ask_on_screen(tmp_path, pipe, options, play):
    """Run the screen as the console does; ``play`` types and checks while the question is open."""
    screen = Screen(
        ComposerState("w", "main", "m", 5.0),
        tmp_path,
        Console(file=StringIO(), width=80, color_system=None),
        arguments={},
        prompt_input=pipe,
        prompt_output=DummyOutput(),
    )
    answers = []

    async def main():
        answers.append(await screen.choose_async("Edit cart.py?", options))
        screen.leave()

    async def player():
        await until(lambda: screen.menu is not None and screen.app.is_running)
        # A key in the first quarter second does not answer: it was pressed before the question.
        await asyncio.sleep(0.4)
        await play(screen)

    running = asyncio.ensure_future(screen.run(main))
    await asyncio.wait_for(player(), timeout=30)
    await asyncio.wait_for(running, timeout=30)
    return screen, answers


async def test_a_pipe_yes_typed_quickly_does_not_answer(clock, tmp_path):
    with create_pipe_input() as pipe:

        async def play(screen):
            pipe.send_text("yes")
            await until(lambda: screen.menu.text == "yes")
            clock.fire()
            await asyncio.sleep(0.1)
            assert screen.menu is not None and screen.menu.text == "yes"
            pipe.send_text("\r")
            await asyncio.sleep(0.1)

        screen, answers = await ask_on_screen(tmp_path, pipe, [YES, ALWAYS, NO], play)
        assert answers == [None] and screen.buffer.text == "yes"


async def test_a_pipe_a_alone_moves_the_highlight_and_keeps_the_question(clock, tmp_path):
    with create_pipe_input() as pipe:

        async def play(screen):
            pipe.send_text("a")
            await until(lambda: screen.menu.index == 1)
            clock.fire()
            await asyncio.sleep(0.1)
            assert screen.menu is not None
            assert screen.menu.shown[screen.menu.index].value == "always"
            pipe.send_text("\x1b")
            await asyncio.sleep(0.1)

        _screen, answers = await ask_on_screen(tmp_path, pipe, [YES, ALWAYS, NO], play)
        assert answers == [None]


async def test_a_pipe_y_alone_answers_after_the_hold(clock, tmp_path):
    with create_pipe_input() as pipe:

        async def play(screen):
            pipe.send_text("y")
            await until(lambda: screen.menu.held is not None)
            clock.fire()

        _screen, answers = await ask_on_screen(tmp_path, pipe, [YES, NO, WHY], play)
        assert answers == ["yes"]


async def test_a_pipe_why_with_a_typed_sentence_is_the_reason(clock, tmp_path):
    with create_pipe_input() as pipe:

        async def play(screen):
            pipe.send_text("Bu değişikliği neden yaptın?")
            await until(lambda: screen.menu.text.endswith("?"))
            pipe.send_text("\r")
            await asyncio.sleep(0.1)

        screen, answers = await ask_on_screen(tmp_path, pipe, [YES, NO, WHY], play)
        assert answers == ["why"] and screen.reply_text == "Bu değişikliği neden yaptın?"


def test_a_key_of_a_hidden_widening_choice_opens_the_list_with_it_highlighted(clock):
    answers = []
    longer = Option("longer", "Allow longer...", key="l", reveals=True)
    hidden = Option(
        "always", "Yes, and stop asking about edits", key="a", widens=True, listed=False
    )
    menu = menu_with(clock, [YES, longer, NO, hidden], answers)
    menu._press("a")
    assert answers == ["longer"] and menu.highlight == "always"
    assert menu.reply == ""
