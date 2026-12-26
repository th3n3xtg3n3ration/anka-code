# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Choices Anka made for the user where the request left something open."""

import pytest

from anka.agent.choices import (
    Choice,
    chosen_by,
    clean,
    from_args,
    from_dicts,
    merge,
    numbered,
    settle,
)
from anka.cli import actions
from anka.execution.autonomous import TaskOutcome

EMPTY = Choice(
    "What does an empty variable mean?",
    "Empty variables count as not set",
    "they are an error",
    "loader.py",
    19,
)
EMPTY_LINE = "Empty variables count as not set (other option: they are an error) - loader.py:19"


def test_the_line_names_the_choice_its_other_option_and_its_place():
    assert EMPTY.text() == EMPTY_LINE
    assert Choice("q?", "c", "o").text() == "c (other option: o)"


def test_the_follow_up_names_what_the_user_saw_and_only_that():
    text = EMPTY.follow_up()
    assert text.startswith('You chose this: "Empty variables count as not set".')
    assert 'Do this instead: "they are an error".' in text
    assert "Place: loader.py:19." in text and "Change only this point" in text


def test_text_from_the_model_is_plain_and_short():
    assert clean("a\x1b[31m\n\tb") == "a [31m b"
    assert len(clean("x" * 500)) == 160
    assert clean("<b>hi</b>\x00") == "<b>hi</b>"


def test_a_choice_needs_a_question_what_was_chosen_and_the_other_option():
    with pytest.raises(ValueError):
        from_args({"question": "", "chosen": "a", "other": "b"})
    with pytest.raises(ValueError):
        from_args({"question": "q", "chosen": "a"})


def test_the_place_is_read_as_the_change_names_it():
    found = from_args({"question": "q", "chosen": "c", "other": "o", "path": ".\\src\\a.py"})
    assert found.path == "src/a.py" and found.place() == "src/a.py"
    assert from_args({"question": "q", "chosen": "c", "other": "o", "line": "x"}).line == 0


def test_only_choices_in_the_change_that_are_new_and_not_answered_by_the_request_are_kept():
    items = [
        Choice("q1", "c1", "o1", "a.py", 3),
        Choice("q2", "c2", "o2", "b.py", 1),  # Not in this change.
        Choice("q1", "c1", "o1", "a.py", 3),  # Said twice.
        Choice("q3", "Use UTF-8", "o3"),  # The request says so already.
        Choice("q4", "c4", "o4"),
    ]
    kept = settle(items, "Write the report. Use utf-8 always.", ["a.py"])
    assert [item.question for item in kept] == ["q1", "q4"]


def test_at_most_five_choices_are_kept():
    items = [Choice(f"q{number}", f"c{number}", "o") for number in range(8)]
    assert len(settle(items, "", ["a.py"])) == 5
    assert settle(items, "", []) == []


def test_the_numbers_the_user_says_pick_one_choice():
    items = [EMPTY, Choice("q2", "c2", "o2")]
    assert numbered(items)[0] == f"1. {EMPTY_LINE}"
    assert chosen_by(items, "2").chosen == "c2"
    for number in ("0", "3", "x", ""):
        with pytest.raises(ValueError):
            chosen_by(items, number)


def test_stored_choices_that_are_not_well_formed_are_left_out():
    stored = [
        EMPTY.to_dict(),
        "junk",
        {"question": ""},
        {"question": "q", "chosen": "c", "other": "o", "line": "x"},
    ]
    found = from_dicts(stored)
    assert found[0] == EMPTY and len(found) == 2 and found[1].line == 0


def test_choices_of_several_tries_are_merged_without_repeats():
    other = Choice("q2", "c2", "o2")
    assert merge([EMPTY], [EMPTY, other]) == [EMPTY, other]


def test_an_unattended_outcome_lists_its_choices():
    outcome = TaskOutcome(status="applied", choices=[EMPTY])
    assert outcome.to_dict()["choices"] == [EMPTY.to_dict()]
    assert TaskOutcome(status="applied").to_dict()["choices"] == []


def test_a_plain_request_can_change_a_choice_by_its_number():
    assert actions.problem("choice", "") and actions.problem("choice", "x")
    assert actions.problem("choice", "1") == ""
    assert actions.describe("choice", "2") == "/choices 2"
