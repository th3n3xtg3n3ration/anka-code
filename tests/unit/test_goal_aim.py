# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
# ruff: noqa: F811  (the console fixture is shared with test_console)
"""/goal-aim: a rough aim becomes one checkable goal; the command runs once, then one yes starts it."""

import pytest

from anka.execution.validation import ConditionResult
from tests.scripted import ScriptedGateway
from tests.unit.test_console import console_shell  # noqa: F401  (the console fixture)

REPLY = "GOAL: The parser accepts empty input.\nCOMMAND: pytest -q tests/test_parse.py\n"


def use(shell, reply, *, returncode=1, ran=True):
    """The model gives `reply`; the one sandbox run gives `returncode`; the box answers `yes`."""
    gateway = ScriptedGateway(reply)
    gateway.endpoints = ()
    shell.gateway = shell.agent.gateway = gateway
    runs = []

    async def condition(command, _changes):
        runs.append(command)
        return ConditionResult(met=returncode == 0, returncode=returncode, ran=ran)

    shell.validator.condition_async = condition
    started = []

    async def start(goal):
        started.append(goal)

    shell._go_goal = start
    return runs, started


def answer(shell, value):
    async def choose(_title, _options, selected=None):
        return value

    shell.screen.choose_async = choose


def test_a_failing_command_is_run_once_then_the_goal_starts_after_yes(console_shell):
    runs, started = use(console_shell, REPLY)
    answer(console_shell, "yes")
    console_shell.run("/goal-aim the parser should take empty input")
    assert runs == ["pytest -q tests/test_parse.py"]
    assert [goal.command for goal in started] == ["pytest -q tests/test_parse.py"]
    assert started[0].task == "The parser accepts empty input."


def test_no_starts_nothing(console_shell):
    _runs, started = use(console_shell, REPLY)
    answer(console_shell, "no")
    text = console_shell.run("/goal-aim the parser")
    assert started == [] and "Nothing was started" in text


def test_a_command_that_passes_already_is_not_a_goal(console_shell):
    _runs, started = use(console_shell, REPLY, returncode=0)
    answer(console_shell, "yes")
    with pytest.raises(RuntimeError, match="already passes"):
        console_shell.run("/goal-aim the parser")
    assert started == []


def test_a_command_that_could_not_run_is_not_a_goal(console_shell):
    _runs, started = use(console_shell, REPLY, ran=False)
    answer(console_shell, "yes")
    with pytest.raises(RuntimeError, match="could not be run"):
        console_shell.run("/goal-aim the parser")
    assert started == []


def test_a_refused_command_never_runs(console_shell):
    runs, started = use(console_shell, "GOAL: wipe it\nCOMMAND: rm -rf /\n")
    answer(console_shell, "yes")
    with pytest.raises(RuntimeError):
        console_shell.run("/goal-aim wipe the disk")
    assert runs == [] and started == []


def test_a_reply_without_a_goal_and_command_is_refused(console_shell):
    runs, started = use(console_shell, "Here is some prose.")
    answer(console_shell, "yes")
    with pytest.raises(RuntimeError, match="did not hold a goal"):
        console_shell.run("/goal-aim the parser")
    assert runs == [] and started == []


def test_an_aim_is_needed(console_shell):
    with pytest.raises(RuntimeError, match="Usage"):
        console_shell.run("/goal-aim ")
