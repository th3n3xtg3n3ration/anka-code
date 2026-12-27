# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What a message typed while Anka works is: a stop, a question, or words for the request."""

import asyncio

import pytest

from anka.agent import talk
from tests.unit.test_console import console_shell  # noqa: F401

# Each line: the message, and what it is. Half are near misses that must not be a stop or a question.
SENTENCES = [
    ("stop", "stop"),
    ("Stop.", "stop"),
    ("enough", "stop"),
    ("that's enough", "stop"),
    ("cancel that", "stop"),
    ("dur", "stop"),
    ("yeter", "stop"),
    ("tamam yeter", "stop"),
    ("Dur artık!", "stop"),
    ("bırak", "stop"),
    ("stop using tabs", None),
    ("yeter ki testler geçsin", None),
    ("bırak öyle kalsın", None),
    ("don't stop", None),
    ("why did you leave those out?", "question"),
    ("but we added them all, right?", "question"),
    ("why not use sqlite instead?", "question"),
    ("neden o ikisini atladın?", "question"),
    ("ama hepsi, değil mi?", "question"),
    ("can you also add a test?", None),
    ("testleri de ekler misin?", None),
    ("add those too", None),
    ("bunları da ekle", None),
    ("o değil, 0.2 olsun", None),
    ("show me", None),
    ("göster", None),
    ("when you finish, run the tests", None),
    ("what you did there is wrong, use tabs", None),
    ("what you did there is not what I meant", None),
    ("is the test failing? then fix it", None),
    ("neden düşüyorsa onu düzelt", None),
    ("hangi dosyada olursa olsun adı değiştir", None),
    ("ne gerekiyorsa yap", None),
    ("hangi dosyadaysa ona dokunma", None),
    ("which file is it in", "question"),
    ("what did you change so far", "question"),
    ("does it work on Windows", "question"),
    ("ne yaptın şimdiye kadar", "question"),
    ("hangi dosyadasın", "question"),
]


@pytest.mark.parametrize("message, expected", SENTENCES)
def test_each_message_is_a_stop_a_question_or_words(message, expected):
    assert talk.kind(message) == expected


def test_a_pasted_text_or_a_command_is_never_a_stop_or_a_question():
    assert talk.kind("stop\nand then tell me why?") is None
    assert talk.kind("/btw why did you do that?") is None
    assert talk.kind("!ls why?") is None
    assert talk.kind("```\nwhy?\n```") is None
    assert talk.kind("why " * 40 + "?") is None  # Too long to be a question in a line.


def test_a_question_word_in_the_middle_is_not_enough_without_a_question():
    assert talk.kind("the test for it: why it fails is in the log") is None


def test_the_stop_words_are_compared_without_case_or_the_curly_apostrophe():
    assert talk.is_stop("That\u2019s enough!")
    assert not talk.is_stop("stop, and then add tests")


def test_console_stop_word_does_what_esc_does(console_shell):  # noqa: F811
    async def work():
        console_shell._work = asyncio.ensure_future(asyncio.sleep(60))
        console_shell.screen.buffer.text = ""
        console_shell._submitted("enough")  # The word, typed while the work goes on.
        with pytest.raises(asyncio.CancelledError):
            await console_shell._work
        return console_shell._work.cancelled(), console_shell.screen.buffer.text

    cancelled, box = asyncio.run(work())
    assert cancelled and box == ""  # Stopped as Esc stops it; the word itself is not kept.
    assert console_shell._stopped_by_word  # The report says so once, then clears it.


def test_console_question_during_work_is_handed_to_the_work(console_shell):  # noqa: F811
    async def work():
        console_shell._inbox = asyncio.Queue()  # Python 3.9 binds it to the running loop.
        console_shell._work = asyncio.ensure_future(asyncio.sleep(60))
        console_shell._submitted("why did you do that?")
        console_shell._work.cancel()
        await asyncio.gather(console_shell._work, return_exceptions=True)

    console_shell.agent.turn = object()  # Stands for a turn in progress.
    asyncio.run(work())
    assert console_shell.screen.waiting == ["why did you do that?"]  # The work takes it.
    console_shell.agent.turn = None
