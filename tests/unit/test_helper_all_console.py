# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/helper all in the console: one yes first, then the folded lines, a joint answer, and a number
that opens one helper's whole answer."""

import asyncio

from anka.cli import helper_console
from tests.unit.test_helper_all import HELPERS, Helpers, write_helpers
from tests.unit.test_helper_run import Screen, console_shell, root  # noqa: F401


def test_the_yes_names_the_helpers_and_the_split_budget(root):  # noqa: F811
    write_helpers(root)
    gateway = Helpers({"reviewer": "R", "okur": "O", "docs": "D"})
    shell = console_shell(root, gateway, Screen(choices=[None]))
    asyncio.run(helper_console.command(shell, "all what do you know about payments"))
    [question] = shell.asked
    assert question.startswith("Ask 3 helpers at once, read only: docs, okur, reviewer.")
    assert "Joint answer" in shell.output() and "Joint line." in shell.output()
    assert shell.output().count("✓ done") == len(HELPERS)


def test_no_yes_means_nothing_is_asked(root):  # noqa: F811
    write_helpers(root)
    gateway = Helpers({})
    shell = console_shell(root, gateway, Screen(), yes=False)
    asyncio.run(helper_console.command(shell, "all what do you know"))
    assert gateway.requests == []
    assert "Nothing was done." in shell.output()


def test_a_number_opens_one_helper_whole_answer(root):  # noqa: F811
    write_helpers(root)
    gateway = Helpers({"reviewer": "The whole reviewer answer.", "okur": "O", "docs": "D"})
    screen = Screen(choices=["2", None])  # The third name in the list (reviewer), then Esc.
    shell = console_shell(root, gateway, screen)
    asyncio.run(helper_console.command(shell, "all what do you know"))
    assert "reviewer: The whole reviewer answer." in shell.output()
    assert [option.value for option in screen.options[0]][:3] == ["0", "1", "2"]


def test_without_a_question_the_usage_is_shown(root):  # noqa: F811
    write_helpers(root)
    shell = console_shell(root, Helpers({}), Screen())
    try:
        asyncio.run(helper_console.command(shell, "all"))
    except RuntimeError as error:
        assert "/helper all WHAT" in str(error)
    else:
        raise AssertionError("no usage")


def test_a_page_asked_in_plain_words_shows_no_menu(root):  # noqa: F811
    write_helpers(root)
    screen = Screen()
    shell = console_shell(root, Helpers({}), screen)
    asyncio.run(helper_console.command(shell, "reviewer page"))
    assert "Job: Helps with reviewer" in shell.output()
    assert screen.options == []
