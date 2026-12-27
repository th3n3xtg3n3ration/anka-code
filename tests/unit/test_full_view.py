# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The chat on the whole screen: it follows the newest line, scrolls, and keeps what was printed."""

from __future__ import annotations

from anka.cli.ui.fullview import FullView
from anka.cli.ui.screen import FULL_LINES, ScreenWriter


def _chat(count: int):
    lines = [f"line {number}" for number in range(count)]
    return FullView(lambda: list(lines)), lines


def _shown(view: FullView, rows: int):
    return view.text(rows).value.split("\n")


def test_follows_the_newest_line_until_scrolled():
    view, _lines = _chat(50)
    assert _shown(view, 5) == ["line 45", "line 46", "line 47", "line 48", "line 49"]


def test_scrolls_back_and_follows_again_at_the_end():
    view, _lines = _chat(50)
    view.move(-10, 5)
    assert _shown(view, 5)[0] == "line 35"
    view.move(-100, 5)
    assert _shown(view, 5)[0] == "line 0"  # Never before the first line.
    view.move(7, 5)
    assert _shown(view, 5)[0] == "line 7"
    view.move(100, 5)
    assert view.top is None  # The end is reached: the view follows again.
    assert _shown(view, 5)[-1] == "line 49"


def test_a_short_chat_and_an_empty_one_do_not_break():
    view, _lines = _chat(2)
    assert _shown(view, 10) == ["line 0", "line 1"]
    view.move(-3, 10)
    assert view.top is None or view.top == 0
    empty = FullView(lambda: [])
    assert empty.text(5).value == ""
    empty.move(-1, 0)  # A window with no rows is one line, never an error.
    assert empty.text(0).value == ""


def test_new_lines_are_seen_while_following():
    lines = ["a", "b"]
    view = FullView(lambda: list(lines))
    lines.extend(["c", "d", "e"])
    assert _shown(view, 2) == ["d", "e"]


def test_toggle_starts_at_the_end_again():
    view, _lines = _chat(20)
    view.toggle()
    assert view.open
    view.move(-5, 4)
    view.toggle()
    view.toggle()
    assert view.open and view.top is None


def test_writer_keeps_printed_lines_and_the_unprinted_rest():
    writer = ScreenWriter()
    writer.write("one\ntwo\n")
    writer.keep(writer.take())
    writer.write("three\nfour\n")
    writer.keep(writer.take())
    assert writer.chat_lines() == ["one", "two", "three", "four"]
    writer.write("five\nsix")  # Not printed yet: the full view still shows it, the last line too.
    assert writer.chat_lines() == ["one", "two", "three", "four", "five", "six"]


def test_writer_keeps_only_the_newest_lines():
    writer = ScreenWriter()
    writer.kept.extend(f"x{number}" for number in range(FULL_LINES + 3))
    assert len(writer.chat_lines()) == FULL_LINES
    assert writer.chat_lines()[-1] == f"x{FULL_LINES + 2}"


def test_scrolling_down_to_the_last_page_follows_again():
    view, _lines = _chat(50)
    view.move(-5, 5)  # Line 40 is the first line of the last page.
    assert view.top == 40
    view.move(5, 5)  # Scrolled onto the last page: the newest lines are followed again.
    assert view.top is None
