# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A program that ends with an error is started again: a few times, each wait longer."""

import asyncio
import sys
from pathlib import Path

import pytest

from anka.agent.programs import MAX_RESTARTS, RESTART_SECONDS, Programs

PYTHON = Path(sys.executable).as_posix()
# Prints one line and ends with the given code; a harmless made program.
FAILS = f"{PYTHON} -c 'import sys; print(\"boom\", flush=True); sys.exit(3)'"
WORKS = f"{PYTHON} -c 'print(\"fine\")'"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def programs(tmp_path, clock):
    programs = Programs(tmp_path, clock=clock)
    notes = []
    programs.notice = lambda template, fields: notes.append(template.format(**fields))
    programs.notes = notes
    yield programs
    programs.close()


async def ended(program):
    for _ in range(200):
        if not program.running:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("the program did not end")


async def test_a_crash_is_started_again_after_its_first_wait(programs, clock):
    first = await programs.start(FAILS)
    await ended(first)
    programs.check_restarts()
    assert first.due == clock.now + RESTART_SECONDS[0]
    assert first in programs.running()  # Shown in /programs while it waits.
    clock.now += RESTART_SECONDS[0] - 1
    programs.check_restarts()
    assert programs.all[0] is first  # Not yet.
    clock.now += 1
    programs.check_restarts()
    second = programs.all[0]
    assert second is not first and second.number == first.number
    assert second.restarts == 1
    assert "started again (attempt 1)" in " ".join(programs.notes)


async def test_the_waits_grow_and_then_it_gives_up(programs, clock):
    program = await programs.start(FAILS)
    waits = []
    for _ in range(MAX_RESTARTS + 1):
        await ended(program)
        programs.check_restarts()
        if program.gave_up:
            break
        waits.append(program.due - clock.now)
        clock.now = program.due
        programs.check_restarts()
        program = programs.all[0]
    assert waits == list(RESTART_SECONDS[:MAX_RESTARTS])
    assert program.gave_up and not program.restarting
    assert any("is not started again" in note for note in programs.notes)
    assert program not in programs.running()


async def test_a_clean_end_is_not_started_again(programs, clock):
    program = await programs.start(WORKS)
    await ended(program)
    programs.check_restarts()
    assert program.due is None and programs.all[0] is program
    assert programs.notes == []


async def test_a_stop_by_the_user_is_not_started_again(programs, clock):
    program = await programs.start(FAILS)
    await ended(program)
    programs.check_restarts()
    assert program.restarting
    await program.stop()
    clock.now += 100
    programs.check_restarts()
    assert programs.all[0] is program and program not in programs.running()


async def test_watches_go_on_with_the_new_start(programs, clock):
    program = await programs.start(FAILS)
    programs.watch(program.number, "boom")
    await ended(program)
    programs.check_restarts()
    clock.now += RESTART_SECONDS[0]
    programs.check_restarts()
    fresh = programs.all[0]
    assert [watch.program for watch in programs.watches] == [fresh]
    assert len(programs.watches) == 1


def test_the_limits_are_small_and_the_waits_grow():
    assert MAX_RESTARTS == 3 and len(RESTART_SECONDS) == MAX_RESTARTS
    assert all(later > earlier for earlier, later in zip(RESTART_SECONDS, RESTART_SECONDS[1:]))
