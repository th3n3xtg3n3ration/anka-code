# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Messages that wait during work: Tab moves the newest to after the work; the order can change."""

from io import StringIO

from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.console import Console

from anka.cli.ui.composer import ComposerState
from anka.cli.ui.screen import Screen


def make_screen(project, pipe):
    return Screen(
        ComposerState("w", "main", "m", 5.0),
        project,
        Console(file=StringIO(), width=80, color_system=None),
        arguments={},
        prompt_input=pipe,
        prompt_output=DummyOutput(),
    )


def test_tab_moves_the_newest_next_step_message_to_after_the_work(tmp_path):
    with create_pipe_input() as pipe:
        screen = make_screen(tmp_path, pipe)
        moved = []
        screen.on_defer = moved.append
        screen.waiting = ["first", "second"]
        assert screen.defer_newest() is True
        assert screen.waiting == ["first"] and screen.later == ["second"]
        assert moved == ["second"]


def test_nothing_waiting_moves_nothing(tmp_path):
    with create_pipe_input() as pipe:
        screen = make_screen(tmp_path, pipe)
        assert screen.defer_newest() is False


def test_the_order_of_the_later_messages_can_change(tmp_path):
    with create_pipe_input() as pipe:
        screen = make_screen(tmp_path, pipe)
        orders = []
        screen.on_reorder = orders.append
        screen.later = ["a", "b", "c"]
        assert screen.move_later(-1) is True
        assert screen.later == ["a", "c", "b"] and orders == [["a", "c", "b"]]
        assert screen.move_later(-1) is True
        assert screen.later == ["a", "b", "c"]
        assert screen.move_later(1) is False  # Already last: nothing moves.


def test_one_message_later_has_no_order_to_change(tmp_path):
    with create_pipe_input() as pipe:
        screen = make_screen(tmp_path, pipe)
        screen.later = ["a"]
        assert screen.move_later(-1) is False


def test_the_waiting_line_is_one_grey_line_with_the_key(tmp_path):
    with create_pipe_input() as pipe:
        screen = make_screen(tmp_path, pipe)
        screen.waiting = ["now one"]
        screen.later = ["after one", "after two"]
        fragments = screen._waiting_text()
        text = "".join(part for _style, part in fragments)
        assert "\n" not in text
        assert "next: now one" in text and "then: after two" in text
        assert "Tab: after this" in text


def test_tab_in_the_console_during_work_defers_before_any_other_offer():
    from types import SimpleNamespace

    from anka.cli.shell import AnkaInteractiveShell

    class Box:
        def __init__(self):
            self.deferred = False

        def defer_newest(self):
            self.deferred = True
            return True

    box = Box()
    shell = SimpleNamespace(
        _work=object(),
        screen=box,
        _offered=("ls", "out"),  # Even with output offered, the waiting message comes first.
        _attach_output=lambda: (_ for _ in ()).throw(AssertionError("not reached")),
    )
    assert AnkaInteractiveShell._take_offer(shell) is True and box.deferred


def test_no_reorder_key_is_an_escape_chord_because_escape_stops_the_work(tmp_path):
    # Esc alone stops the work, so Esc followed by an arrow would stop it too.
    with create_pipe_input() as pipe:
        screen = make_screen(tmp_path, pipe)
        keys = [tuple(binding.keys) for binding in screen._screen_keys().bindings]
        assert ("escape", "up") not in keys and ("escape", "down") not in keys
        assert ("[",) in keys and ("]",) in keys
