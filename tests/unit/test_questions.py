# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""One question at a time: the rules decide what is asked, the model only words it."""

import pytest

from anka.agent.questions import MAX_QUESTIONS, Question, Round, is_fit, parse_question

REPLY = """QUESTION: Which database should the notes use?
OPTION: SQLite
OPTION: Postgres
ADVICE: 1
CODE: no"""


def question(text="Which database?", options=("SQLite", "Postgres"), advice=0, code=False):
    return Question(text=text, options=list(options), advice=advice, answerable_by_code=code)


def test_the_model_reply_is_read_into_one_question():
    found = parse_question(REPLY)
    assert found.text == "Which database should the notes use?"
    assert found.options == ["SQLite", "Postgres"] and found.advice == 0
    assert found.answerable_by_code is False


def test_a_broken_or_hostile_reply_gives_no_question():
    assert parse_question("") is None
    assert parse_question("OPTION: a\nOPTION: b") is None
    assert parse_question("QUESTION: ok\nOPTION: a\nADVICE: x\nCODE: yes")  # Still a question.


def test_a_question_the_code_can_answer_is_never_asked():
    rules = Round()
    assert rules.offer(question(code=True)) is None
    assert rules.skipped == 1 and rules.asked == []


@pytest.mark.parametrize(
    "bad",
    [
        question(text=""),
        question(text="two\nlines"),
        question(options=("only one",)),
        question(options=("a", "b", "c", "d", "e")),
        question(options=("a", "")),
        question(advice=5),
    ],
)
def test_a_question_that_is_not_well_formed_is_not_asked(bad):
    assert is_fit(bad) is False
    assert Round().offer(bad) is None


def test_at_most_five_questions_are_asked_and_then_the_round_ends():
    rules = Round()
    asked = [rules.offer(question(text=f"Question {n}?")) for n in range(MAX_QUESTIONS + 2)]
    assert [item is not None for item in asked] == [True] * MAX_QUESTIONS + [False, False]
    assert rules.done is True


def test_a_repeated_question_is_dropped():
    rules = Round()
    assert rules.offer(question()) is not None
    assert rules.offer(question(text="WHICH DATABASE?")) is None


def test_enter_takes_the_advice_and_a_number_picks_an_option():
    rules = Round()
    rules.offer(question(advice=1))
    assert rules.answer("") == "Postgres"
    rules.offer(question(text="Which language?", options=("Python", "Go")))
    assert rules.answer("2") == "Go"


def test_free_text_is_kept_and_cut_to_a_line_length():
    rules = Round()
    rules.offer(question())
    assert rules.answer("x" * 1000) == "x" * 300


def test_enough_ends_the_round_without_an_answer():
    rules = Round()
    rules.offer(question())
    assert rules.answer("enough") == ""
    assert rules.done is True and rules.answers == []
    assert rules.offer(question(text="Another?")) is None


def test_an_answer_needs_a_question_first():
    with pytest.raises(ValueError):
        Round().answer("yes")


def test_the_brief_holds_the_answers_so_far():
    rules = Round()
    rules.offer(question())
    rules.answer("1")
    assert rules.brief() == "Q: Which database?\nA: SQLite"
