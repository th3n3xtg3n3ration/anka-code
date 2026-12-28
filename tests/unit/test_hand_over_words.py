# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Handing work to another conversation keeps the task; a new conversation keeps its first words."""

import pytest

from anka.cli import actions, plain_words
from tests.unit.test_say_it import shell  # noqa: F401


@pytest.mark.parametrize(
    "sentence",
    [
        "bu işi başka bir konuşmaya ver",
        "şu işi öbür bir konuşmaya devret",
        "hand this to another conversation",
        "hand it over to another session",
    ],
)
def test_handing_this_work_over_carries_the_last_request(sentence):
    assert plain_words.pick(sentence) == ("session_start", "")


@pytest.mark.parametrize(
    "sentence, task",
    [
        ("ayrı bir konuşmada yap: testleri düzelt", "testleri düzelt"),
        ("başka bir konuşmada yap: README dosyasını güncelle", "README dosyasını güncelle"),
        ("do this in a separate conversation: fix the failing test", "fix the failing test"),
    ],
)
def test_a_task_said_for_another_conversation_is_its_first_request(sentence, task):
    assert plain_words.pick(sentence) == ("session_start", task)


@pytest.mark.parametrize(
    "sentence, task",
    [
        ("start a new conversation: fix the readme", "fix the readme"),
        ("yeni konuşma aç: README dosyasını düzelt", "README dosyasını düzelt"),
    ],
)
def test_a_new_conversation_keeps_its_first_words(sentence, task):
    assert plain_words.pick(sentence) == ("new", task)


def test_the_new_conversation_question_says_it_in_plain_words():
    assert actions.plain_question("new") == "Start a new conversation?"
    assert actions.plain_question("mode_auto") == ""


def test_the_carried_work_is_the_last_request_and_what_was_done(shell):  # noqa: F811
    shell.last_request = ("", "Fix the discount in cart.py")
    shell.last_done = None
    title, work = shell._carried_work()
    assert title == "Fix the discount in cart.py"
    assert work == "Fix the discount in cart.py"
