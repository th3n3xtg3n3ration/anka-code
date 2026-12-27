# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
# ruff: noqa: F811  (the console fixture is shared with test_console)
"""Tables of an answer, copied as CSV or Markdown; no table is invented, nothing is changed."""

import csv
import io

import pytest

from anka.cli import tables
from tests.unit.test_console import console_shell  # noqa: F401  (the console fixture)

ANSWER = """Here are the sales.

| Item | Price | Note |
| --- | ---: | :--- |
| Tea | 3.50 | hot, \\| iced |
| "Cake" | 4 | a, b |

Another one:

| x | y |
|---|---|
| 1 | 2 |
"""


def test_every_table_is_found_in_order_with_its_cells():
    found = tables.find_tables(ANSWER)
    assert len(found) == 2
    assert found[0][0] == ["Item", "Price", "Note"]
    assert found[0][1] == ["Tea", "3.50", "hot, | iced"]  # An escaped bar is a bar, not a border.
    assert found[1] == [["x", "y"], ["1", "2"]]


def test_text_that_is_not_a_table_gives_none():
    assert tables.find_tables("a | b\nno separator here\n") == []
    assert tables.find_tables("") == []


def test_a_short_row_is_filled_and_a_long_one_is_cut():
    text = "| a | b |\n|---|---|\n| 1 |\n| 2 | 3 | 4 |\n"
    assert tables.find_tables(text) == [[["a", "b"], ["1", ""], ["2", "3"]]]


def test_csv_quotes_what_needs_quotes_and_reads_back_the_same():
    table = tables.find_tables(ANSWER)[0]
    text = tables.to_csv(table)
    assert list(csv.reader(io.StringIO(text))) == table


def test_markdown_escapes_the_bars_in_cells_again():
    text = tables.to_markdown([["a", "b"], ["x|y", "z"]])
    assert text == "| a | b |\n| --- | --- |\n| x\\|y | z |\n"
    assert tables.find_tables(text) == [[["a", "b"], ["x|y", "z"]]]


def test_copy_table_puts_the_chosen_table_on_the_clipboard(console_shell, monkeypatch):
    console_shell.view.last_answer = ANSWER
    copied = []
    monkeypatch.setattr(console_shell, "_to_clipboard", copied.append)
    console_shell.run("/copy table")
    assert copied[-1].startswith("Item,Price,Note")
    console_shell.run("/copy table 2 md")
    assert copied[-1] == "| x | y |\n| --- | --- |\n| 1 | 2 |\n"


def test_copy_table_without_a_table_says_so_and_copies_nothing(console_shell, monkeypatch):
    console_shell.view.last_answer = "no table here"
    copied = []
    monkeypatch.setattr(console_shell, "_to_clipboard", copied.append)
    with pytest.raises(RuntimeError, match="no table"):
        console_shell.run("/copy table")
    assert copied == []
