# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plain sentences that start and stop the voice of the console, and the F5 key that does the same."""

import pytest
from prompt_toolkit.input import create_pipe_input

from anka.cli import voice_words
from tests.unit.test_say_why import make_screen


@pytest.mark.parametrize(
    "sentence, expected",
    [
        ("sesle konuşmak istiyorum", ("voice_start", "")),
        ("let me talk", ("voice_start", "")),
        ("let me speak.", ("voice_start", "")),
        ("I want to talk", ("voice_start", "")),
        ("sesi kapat", ("voice_stop", "")),
        ("Sesi kapat!", ("voice_stop", "")),
        ("stop listening", ("voice_stop", "")),
    ],
)
def test_plain_sentences_start_and_stop_the_voice(sentence, expected):
    assert voice_words.pick(sentence) == expected


@pytest.mark.parametrize(
    "sentence",
    [
        "write a program that lets me talk to a server",
        "sesi kapat ve testleri çalıştır",
        "let me talk about the design of the parser in detail",
        "konuşma modülünü düzelt",
    ],
)
def test_requests_that_only_mention_the_voice_stay_requests(sentence):
    assert voice_words.pick(sentence) is None


async def test_f5_calls_the_voice_key(tmp_path):
    with create_pipe_input() as pipe:
        import asyncio

        screen = make_screen(tmp_path, pipe)
        presses = []
        screen.on_voice_key = lambda: presses.append(1)
        screen.on_submit = lambda _text: None
        running = asyncio.ensure_future(screen.read_async())
        await asyncio.sleep(0.1)
        pipe.send_text("\x1b[15~")  # F5 as the terminal sends it.
        await asyncio.sleep(0.1)
        pipe.send_text("\x04")
        with pytest.raises(EOFError):
            await asyncio.wait_for(running, timeout=5)
        assert presses == [1]
