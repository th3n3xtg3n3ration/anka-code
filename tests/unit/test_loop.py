# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The /loop timer, checked with a fake clock: nothing here waits for real time."""

import asyncio

import pytest

from anka.cli.loop import (
    DEFAULT_RUNS,
    MIN_SECONDS,
    POLL_SECONDS,
    REASON_LIMIT,
    TimedLoop,
    parse_interval,
    run_timer,
)
from tests.unit.test_console import console_shell  # noqa: F401  (the fixture)


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.mark.parametrize(
    ("text", "seconds"),
    [("1m", 60.0), ("5m", 300.0), ("2h", 7200.0), ("90s", 90.0), (" 3 m ", 180.0)],
)
def test_intervals_are_read_in_seconds_minutes_and_hours(text, seconds):
    assert parse_interval(text) == seconds


@pytest.mark.parametrize("text", ["30s", "59s", "0m", "5", "1d", "soon", ""])
def test_too_short_or_unreadable_intervals_are_refused(text):
    with pytest.raises(ValueError):
        parse_interval(text)


def test_the_minimum_is_a_minute():
    assert MIN_SECONDS == 60 and parse_interval(f"{MIN_SECONDS}s") == 60.0


def test_a_request_waits_for_its_interval_and_for_an_idle_console(clock):
    timer = TimedLoop("fix", 60.0, clock=clock)
    assert not timer.due(busy=False)
    clock.now += 60
    assert timer.due(busy=False)
    assert not timer.due(busy=True)


def test_each_run_moves_the_next_one_by_the_interval(clock):
    timer = TimedLoop("fix", 60.0, clock=clock)
    clock.now += 60
    timer.fired()
    assert timer.runs == 1 and not timer.due(busy=False)
    clock.now += 59
    assert not timer.due(busy=False)
    clock.now += 1
    assert timer.due(busy=False)


def test_the_run_limit_stops_the_loop(clock):
    assert DEFAULT_RUNS == 20
    timer = TimedLoop("fix", 60.0, runs=2, clock=clock)
    clock.now += 60
    timer.fired()
    assert timer.active
    clock.now += 60
    timer.fired()
    assert not timer.active and timer.reason == "the run limit is reached"
    assert not timer.due(busy=False)


def test_stop_keeps_the_first_reason(clock):
    timer = TimedLoop("fix", 60.0, clock=clock)
    timer.stop("stopped by you")
    timer.stop("a permission was declined")
    assert not timer.active and timer.reason == "stopped by you"


async def test_timer_fires_only_when_idle_and_within_budget(clock):
    timer = TimedLoop("fix", 60.0, clock=clock)
    fired_at, busy_until = [], clock.now + 100
    sleeps = []

    async def sleep(seconds):
        sleeps.append(seconds)
        clock.now += seconds
        assert len(sleeps) < 1000, "the timer never stopped"

    def fire(text):
        assert text == "fix"
        fired_at.append(clock.now)
        if len(fired_at) == 2:
            timer.stop("test is over")

    await run_timer(
        timer,
        busy=lambda: clock.now < busy_until,
        spent=lambda: 0.0,
        budget=5.0,
        fire=fire,
        sleep=sleep,
    )
    assert set(sleeps) == {POLL_SECONDS}
    # Due at 160 but busy until 200: it waits for the idle console, then runs.
    assert fired_at[0] == 200.0
    assert fired_at[1] == fired_at[0] + 60.0


async def test_timer_stops_when_the_session_budget_is_used_up(clock):
    timer = TimedLoop("fix", 60.0, clock=clock)
    fired = []

    async def sleep(seconds):
        clock.now += seconds

    await run_timer(
        timer,
        busy=lambda: False,
        spent=lambda: 5.0,
        budget=5.0,
        fire=fired.append,
        sleep=sleep,
    )
    assert fired == [] and not timer.active
    assert timer.reason == "the session budget is used up"


def test_the_console_starts_lists_and_stops_a_loop(console_shell):  # noqa: F811
    assert "No loop runs" in console_shell.run("/loop")
    with pytest.raises(ValueError, match="shortest interval"):
        console_shell.run("/loop 30s fix")
    with pytest.raises(RuntimeError, match="Usage"):
        console_shell.run("/loop 5m")
    assert "Loop started" in console_shell.run("/loop 5m fix the tests")
    assert console_shell._timer.active and console_shell._timer.interval == 300
    assert "fix the tests" in console_shell.run("/loop")
    with pytest.raises(RuntimeError, match="already"):
        console_shell.run("/loop 5m again")
    assert "Loop stopped" in console_shell.run("/loop stop")
    assert not console_shell._timer.active
    with pytest.raises(RuntimeError, match="No loop"):
        console_shell.run("/loop stop")


def test_escape_stops_the_loop(console_shell):  # noqa: F811
    console_shell.run("/loop 5m fix the tests")
    console_shell._interrupt()
    assert not console_shell._timer.active
    assert console_shell._timer.reason == "stopped by you"


def test_a_loop_never_queues_while_the_console_is_busy(console_shell):  # noqa: F811
    console_shell.run("/loop 5m fix the tests")
    console_shell._work = object()  # Stands for a turn in progress.
    assert console_shell._timer_busy()
    console_shell._work = None
    assert console_shell._timer_busy()  # No input queue yet: nothing may run.


def test_a_loop_is_refused_when_the_budget_is_already_used(console_shell):  # noqa: F811
    console_shell.state.cost_usd = console_shell.cfg.budget.max_usd_per_task
    with pytest.raises(RuntimeError, match="Loop not started: the session budget is used up"):
        console_shell.run("/loop 5m fix")
    assert not console_shell._timer_active()


def test_every_loop_end_is_announced_with_its_reason(console_shell):  # noqa: F811
    console_shell.run("/loop 5m fix the tests")
    timer = console_shell._timer
    timer.stop(REASON_LIMIT)
    console_shell.console.file.seek(0)
    console_shell.console.file.truncate()
    console_shell._stop_timer("")
    assert "Loop stopped: the run limit is reached" in console_shell.console.file.getvalue()
    console_shell.console.file.seek(0)
    console_shell.console.file.truncate()
    console_shell._stop_timer("stopped by you")  # Already announced: nothing more.
    assert console_shell.console.file.getvalue() == ""


async def test_a_declined_turn_stops_the_loop(console_shell, monkeypatch):  # noqa: F811
    from types import SimpleNamespace

    await console_shell.handle("/loop 5m fix the tests")
    timer = console_shell._timer

    async def declined(*_args, **_kwargs):
        return SimpleNamespace(
            status="declined",
            text="",
            changed=[],
            seconds=0.0,
            console=None,
            choices=[],
            validation=None,
            usage=SimpleNamespace(total_tokens=0, cost_usd=0.0, models=[]),
        )

    monkeypatch.setattr(console_shell.agent, "run", declined)
    monkeypatch.setattr(console_shell, "_model_name", lambda: "m")
    monkeypatch.setattr(console_shell.gateway, "context_window", lambda _model: 1000)
    await console_shell._run_agent("fix the tests")
    assert not timer.active and timer.reason == "a permission was declined"
    assert console_shell._timer_task is None


async def test_a_withdrawn_request_is_skipped_by_the_console(console_shell, monkeypatch):  # noqa: F811
    from anka.cli.shell import ExitConsole

    handled = []

    async def handle_and_report(text):
        handled.append(text)
        raise ExitConsole

    async def feed():
        while console_shell._inbox is None:
            await asyncio.sleep(0)
        console_shell._inbox.put_nowait("taken back")
        console_shell._inbox.put_nowait("kept")

    monkeypatch.setattr(console_shell, "_handle_and_report", handle_and_report)
    console_shell.screen.withdrawn = ["taken back"]
    feeder = asyncio.ensure_future(feed())
    await asyncio.wait_for(console_shell._serve(), timeout=5)
    await feeder
    assert handled == ["kept"] and console_shell.screen.withdrawn == []
