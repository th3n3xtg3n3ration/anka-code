# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Any key stops an answer that is read aloud, once, and the key still does what it always does."""

import asyncio

import pytest
from prompt_toolkit.input import create_pipe_input

from tests.unit.test_say_why import make_screen


def _reading(screen):
    state = {"reading": True, "stops": 0}

    def stop():
        state.update(reading=False, stops=state["stops"] + 1)

    screen.reading_now = lambda: state["reading"]
    screen.stop_reading = stop
    return state


async def _type(screen, pipe, *parts, before_each=lambda: None):
    """Type into the running box; returns what was sent."""
    sent = []
    screen.on_submit = sent.append
    running = asyncio.ensure_future(screen.read_async())
    await asyncio.sleep(0.1)
    for part in parts:
        before_each()
        pipe.send_text(part)
        await asyncio.sleep(0.1)
    pipe.send_text("\x04")
    with pytest.raises(EOFError):
        await asyncio.wait_for(running, timeout=5)
    return sent


@pytest.mark.parametrize("typed", ["hello", "\x1b[200~hello\x1b[201~"], ids=["keys", "paste"])
async def test_the_first_key_stops_the_reading_and_is_not_eaten(tmp_path, typed):
    with create_pipe_input() as pipe:
        screen = make_screen(tmp_path, pipe)
        state = _reading(screen)
        assert await _type(screen, pipe, typed, "\r") == ["hello"]
        assert state == {"reading": False, "stops": 1}


async def test_enter_stops_the_reading_and_still_sends(tmp_path):
    with create_pipe_input() as pipe:
        screen = make_screen(tmp_path, pipe)
        state = _reading(screen)

        def reads_again():
            state["reading"] = True

        assert await _type(screen, pipe, "hello", "\r", before_each=reads_again) == ["hello"]
        assert state["stops"] == 2
