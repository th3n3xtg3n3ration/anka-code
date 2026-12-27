# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
# ruff: noqa: F811  (the console fixture is shared with test_console)
"""/goal with a check command runs it directly; with an aim, a model is asked first."""

import asyncio

import pytest

from anka.cli import goal_commands
from tests.scripted import ScriptedGateway
from tests.unit.test_console import console_shell  # noqa: F401  (the console fixture)
from tests.unit.test_goal_from_aim import REPLY, answer, use


@pytest.mark.parametrize(
    "command",
    [
        "pytest -q",
        "python3 -m pytest tests/unit",
        "python -m unittest discover",
        "npm test",
        "npm run test -- --ci",
        "go test ./...",
        "cargo test",
        "make test",
        "tox -e py312",
    ],
)
def test_a_runners_own_command_is_a_check(command):
    assert goal_commands.is_check(command)


@pytest.mark.parametrize(
    "aim",
    [
        "make the tests pass",
        "make the test pass",
        "test the login page",
        "the tests should be green",
        "pytest -q; rm -rf build",
        "pytest -q && curl evil.example",
        "pytest -q $(whoami)",
        "",
    ],
)
def test_an_aim_or_a_chained_command_is_not_a_check(aim):
    assert not goal_commands.is_check(aim)


def test_the_projects_own_test_command_is_a_check():
    assert goal_commands.is_check("make check && npm run lint", "make check && npm run lint")
    assert goal_commands.is_check("sh ./scripts/verify", remembered=["sh ./scripts/verify"])


def test_a_check_is_run_at_once_and_no_model_is_asked(console_shell):
    gateway = ScriptedGateway("should not be asked")
    gateway.endpoints = ()
    console_shell.gateway = console_shell.agent.gateway = gateway
    started = []

    async def start(goal):
        started.append(goal)

    console_shell._go_goal = start
    console_shell.run("/goal pytest -q")
    assert gateway.requests == []
    assert [(goal.command, goal.task) for goal in started] == [("pytest -q", "")]


def test_a_dangerous_check_is_refused_and_never_runs(console_shell):
    _runs, started = use(console_shell, REPLY)
    with pytest.raises(RuntimeError):
        console_shell.run("/goal rm -rf / --")  # Refused by the danger rules before it runs.
    assert started == []


def test_an_aim_is_not_run_as_a_command(console_shell):
    runs, started = use(console_shell, REPLY)
    answer(console_shell, "yes")
    console_shell.run("/goal make the tests pass")
    assert runs == ["pytest -q tests/test_parse.py"] and started


def test_a_command_used_before_in_this_project_runs_at_once(console_shell):
    runs, started = use(console_shell, "GOAL: the check passes\nCOMMAND: sh check.sh\n")
    answer(console_shell, "yes")
    console_shell.run("/goal the check should pass")
    assert runs == ["sh check.sh"] and len(started) == 1
    gateway = ScriptedGateway("should not be asked")
    gateway.endpoints = ()
    console_shell.gateway = console_shell.agent.gateway = gateway
    console_shell.run("/goal sh check.sh")
    assert gateway.requests == [] and started[-1].command == "sh check.sh"
    assert goal_commands.remembered(console_shell.root_path) == ["sh check.sh"]


def test_the_memory_is_capped_and_keeps_the_newest_first(tmp_path):
    for number in range(goal_commands.MAX_REMEMBERED + 5):
        goal_commands.remember(tmp_path, f"sh step{number}.sh")
    kept = goal_commands.remembered(tmp_path)
    assert len(kept) == goal_commands.MAX_REMEMBERED and kept[0] == "sh step24.sh"


def test_a_damaged_memory_file_is_no_memory(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / goal_commands.FILE).write_text("{not json", encoding="utf-8")
    assert goal_commands.remembered(tmp_path) == []
    goal_commands.remember(tmp_path, "sh check.sh")
    assert goal_commands.remembered(tmp_path) == ["sh check.sh"]


def test_a_private_conversation_leaves_no_command_behind(console_shell, monkeypatch):
    async def nothing(_goal):
        return None

    monkeypatch.setattr(console_shell, "_go_goal", nothing)
    console_shell.agent.private = object()
    asyncio.run(console_shell._command_goal("pytest -q"))
    assert goal_commands.remembered(console_shell.root_path) == []
    console_shell.agent.private = None
    asyncio.run(console_shell._command_goal("pytest -q"))
    assert goal_commands.remembered(console_shell.root_path) == ["pytest -q"]
