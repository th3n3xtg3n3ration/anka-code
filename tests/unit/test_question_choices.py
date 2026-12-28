# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The question shows three choices: Yes, Allow longer..., No. The rest sit behind it.

Who could be misled: the user would say yes to a longer right without seeing it (the longer list
is only what the question could keep, and its keys answer at once as they always did), or a
narrow screen would hide the answer that matters (the short list is checked at 60 and 100 columns).
"""

from io import StringIO
from types import SimpleNamespace

import pytest
from rich.console import Console

from anka.agent.events import Approval, FileChange
from anka.cli.ui.agent_view import AgentView
from anka.cli.ui.select import MenuView, Option

COMMAND = Approval(
    "command",
    "Run this command?",
    "pytest -q\nRuns the tests",
    rule="write:pytest -q",
    wide="sandbox:write",
)


class Scripted:
    """A screen that answers each question in turn; it keeps what each question offered."""

    def __init__(self, *answers):
        self.state = SimpleNamespace(mode="ask")
        self.answers = list(answers)
        self.listed = []
        self.offered = []
        self.reply_text = ""
        self.menu_highlight = ""

    def set_title(self, _text):
        pass

    def rows(self):
        return 40

    async def choose_async(self, _title, options, **_kwargs):
        self.listed.append([option.value for option in options if option.listed])
        self.offered.append([(option.value, option.key, option.listed) for option in options])
        return self.answers.pop(0)

    async def ask_reason(self, _text):
        return ""


def view_for(*answers):
    screen = Scripted(*answers)
    return AgentView(Console(file=StringIO(), width=100), screen), screen


def change(root, relative):
    return FileChange(relative, None, b"x = 1\n")


async def test_the_first_question_shows_three_choices_for_a_command(tmp_path):
    view, screen = view_for("no")
    await view.approve(COMMAND)
    assert screen.listed[0] == ["yes", "longer", "no"]
    # Every choice is still there, under its key, for those who type it.
    assert {"hour", "day", "chat", "always", "wide", "why"} <= {
        item[0] for item in screen.offered[0]
    }


async def test_allow_longer_lists_what_fits_this_action_and_a_choice_answers(tmp_path):
    view, screen = view_for("longer", "hour")
    decision = await view.approve(COMMAND)
    assert screen.listed[1] == ["wide", "hour", "day", "chat", "always"]
    assert decision.allowed and decision.always and decision.span == "hour"


async def test_a_key_of_a_choice_not_listed_still_answers_at_once():
    view, screen = view_for("always")
    decision = await view.approve(COMMAND)
    assert screen.listed == [["yes", "longer", "no"]]
    # The menu binds the key of every choice; the one not listed is still under "a".
    assert ("always", "a", False) in screen.offered[0]
    assert decision.allowed and decision.always and decision.span == ""


async def test_escape_in_the_longer_list_goes_back_to_the_short_one():
    view, screen = view_for("longer", None, "yes")
    decision = await view.approve(COMMAND)
    assert screen.listed[0] == screen.listed[2] == ["yes", "longer", "no"]
    assert decision.allowed and not decision.always


async def test_an_edit_in_a_folder_offers_the_folder_and_always_when_longer(tmp_path):
    approval = Approval(
        "edit",
        "Create src/c.py?",
        change=change(tmp_path, "src/c.py"),
        folder="src/",
    )
    view, screen = view_for("longer", "folder")
    decision = await view.approve(approval)
    assert screen.listed[0] == ["yes", "longer", "no"]
    assert screen.listed[1] == ["folder", "always"]
    assert decision.allowed and decision.folder


async def test_a_question_a_rule_asks_keeps_two_choices_and_why():
    view, screen = view_for("no")
    await view.approve(
        Approval("command", "Run this command?", "pytest -q", asked_by="ask: a rule")
    )
    assert screen.listed == [["yes", "no", "why"]]


@pytest.mark.parametrize("columns", [60, 100])
def test_the_short_list_fits_one_line_at_60_and_100_columns(columns):
    short = [
        Option("yes", "Yes", key="y"),
        Option("longer", "Allow longer...", key="l"),
        Option("no", "No, stop here", key="n"),
    ]
    menu = MenuView(
        "Run this command?", short, lambda _value: None, columns=lambda: columns, inline=True
    )
    shown = "".join(text for _style, text in menu._render())
    assert "Allow longer" in shown and "for an hour" not in shown
    # Title, the three choices (one row each when they do not fit one row), and the hint.
    assert shown.count("\n") <= 5


def test_a_long_choice_is_cut_so_its_key_stays_on_its_row_at_60_columns():
    long = Option("always", "Yes, always allow " + "x" * 120 + " in this project", key="a")
    menu = MenuView("Run?", [long], lambda _value: None, columns=lambda: 60)
    lines = "".join(text for _style, text in menu._render()).split("\n")
    row = [line for line in lines if line.rstrip().endswith("a")]
    assert row and all(len(line) <= 60 for line in lines)
