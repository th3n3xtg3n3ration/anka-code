# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
# ruff: noqa: F811  (the console fixture is shared with test_console)
"""/ask-me: one question at a time in the box; enough ends it; then the task goes on with the answers."""

from tests.scripted import ScriptedGateway
from tests.unit.test_console import console_shell  # noqa: F401  (the console fixture)

QUESTION = (
    "QUESTION: Which storage should the notes use?\n"
    "OPTION: A JSON file per note\n"
    "OPTION: One SQLite file\n"
    "ADVICE: 2\n"
    "CODE: no\n"
)
DONE = "Done."


def use(shell, *replies):
    """The console and its agent both talk to one scripted model."""
    gateway = ScriptedGateway(*replies)
    gateway.endpoints = ()  # The console asks the router which models are small; none here.
    shell.gateway = shell.agent.gateway = gateway
    return gateway


def picks(shell, *values):
    """The box answers with these values, one per question, in order."""
    seen = []

    async def choose(title, options, selected=None):
        seen.append((title, [option.value for option in options], selected))
        return values[len(seen) - 1]

    shell.screen.choose_async = choose
    return seen


def test_one_question_is_put_in_the_box_with_the_advice_selected(console_shell):
    use(console_shell, QUESTION, "No more questions.", DONE)
    seen = picks(console_shell, "1")
    console_shell.run("/ask-me add notes")
    title, values, selected = seen[0]
    assert title == "Which storage should the notes use?"
    assert values[:2] == ["1", "2"] and values[-1] == "enough"
    assert selected == "2"  # Enter takes the advice: option two.


def test_the_answer_goes_into_the_task_that_runs(console_shell):
    gateway = use(console_shell, QUESTION, "No more questions.", DONE)
    picks(console_shell, "2")
    console_shell.run("/ask-me add notes")
    sent = [request.prompt for request in gateway.requests]
    assert any("Q: Which storage should the notes use?" in text for text in sent)
    assert any("A: One SQLite file" in text for text in sent)


def test_enough_ends_the_questions_and_the_task_goes_on(console_shell):
    gateway = use(console_shell, QUESTION, DONE)
    seen = picks(console_shell, "enough")
    console_shell.run("/ask-me add notes")
    assert len(seen) == 1
    assert (
        len(gateway.requests) == 2
    )  # One question, then the task itself, with no second question.


def test_a_question_the_code_can_answer_is_not_asked(console_shell):
    use(console_shell, QUESTION.replace("CODE: no", "CODE: yes"), DONE)
    seen = picks(console_shell)
    console_shell.run("/ask-me add notes")
    assert seen == []


def test_an_aim_is_needed(console_shell):
    import pytest

    with pytest.raises(RuntimeError, match="Usage"):
        console_shell.run("/ask-me ")
