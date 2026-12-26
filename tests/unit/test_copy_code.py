# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/copy 2 takes the answer before the last one; /copy code takes the code blocks of the last."""

import asyncio

from anka.cli.copy_text import answer_back, code_blocks, first_line
from anka.conversation.session import ConversationTurn
from tests.unit.test_say_it import shell  # noqa: F401  (the console fixture)

# The fixture is the one of test_say_it; pytest passes it by name.
# ruff: noqa: F811

TWO_BLOCKS = "Here.\n\n```python\nprint('a')\n```\n\nand\n\n```\n\nplain text\n```\n"


def test_code_blocks_are_the_code_without_the_fence_or_language():
    assert code_blocks(TWO_BLOCKS) == ["print('a')", "plain text"]
    assert code_blocks("no code here") == []
    assert code_blocks("```\n\n```\n") == []  # An empty block is nothing to copy.


def test_an_unclosed_fence_is_not_taken_for_code():
    assert code_blocks("```python\nprint(1)\n") == []


def test_answer_back_counts_from_the_end():
    answers = ["first", "second", "third"]
    assert answer_back(answers, 1) == "third"
    assert answer_back(answers, 2) == "second"
    assert answer_back(answers, 4) == "" and answer_back(answers, 0) == ""


def test_first_line_skips_blank_lines():
    assert first_line("\n  \n  x = 1\n") == "x = 1"
    assert first_line("") == ""


def add(shell, answer):
    session = shell.agent.sessions.get_or_create_session()
    session.add_turn(ConversationTurn(f"turn-{len(session.turns)}", "request", answer))


def test_copy_two_takes_the_answer_before_the_last(shell, monkeypatch):
    copied = []
    monkeypatch.setattr(shell, "_to_clipboard", copied.append)
    add(shell, "older answer")
    add(shell, "newest answer")
    asyncio.run(shell._command_copy("2"))
    assert copied == ["older answer"]


def test_copy_two_with_one_answer_says_there_is_none(shell, monkeypatch):
    monkeypatch.setattr(shell, "_to_clipboard", lambda text: None)
    add(shell, "only")
    try:
        asyncio.run(shell._command_copy("2"))
    except RuntimeError as exc:
        assert "2" in str(exc)
    else:
        raise AssertionError("two answers back must not copy anything")


def test_copy_code_with_one_block_copies_it_without_a_question(shell, monkeypatch):
    copied = []
    monkeypatch.setattr(shell, "_to_clipboard", copied.append)
    add(shell, "Use this:\n```sh\nls -la\n```\n")
    asyncio.run(shell._command_copy("code"))
    assert copied == ["ls -la"]
    assert shell.questions == []


def test_copy_code_with_several_blocks_asks_which_one(shell, monkeypatch):
    copied = []
    monkeypatch.setattr(shell, "_to_clipboard", copied.append)
    add(shell, TWO_BLOCKS)
    shell.answer = "1"
    asyncio.run(shell._command_copy("code"))
    assert shell.questions and shell.questions[0][0] == "Which code to copy?"
    assert copied == ["plain text"]


def test_copy_code_without_code_says_so(shell, monkeypatch):
    monkeypatch.setattr(shell, "_to_clipboard", lambda text: None)
    add(shell, "no code in this one")
    try:
        asyncio.run(shell._command_copy("code"))
    except RuntimeError as exc:
        assert "no code" in str(exc)
    else:
        raise AssertionError("an answer without code must not copy")


def test_leaving_says_how_to_go_on_only_when_there_was_a_request(shell):
    assert shell._leaving_line() == ""
    add(shell, "an answer")
    shell.agent.sessions.save_session(shell.agent.sessions.get_or_create_session())
    assert shell._leaving_line() == "To go on with this conversation: anka --continue"
