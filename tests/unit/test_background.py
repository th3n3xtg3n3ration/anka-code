# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Commands that go on in the background, what a turn waits for, and what keeps the computer awake."""

import asyncio
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from anka.agent import Decision
from anka.agent.programs import BACKGROUND_SECONDS, Programs
from anka.cli import shell as shell_module
from anka.cli.shell import ExitConsole
from anka.execution.isolation import seconds_of
from tests.scripted import MODEL, call
from tests.unit.test_agent import make, needs_commands, needs_sandbox
from tests.unit.test_console import console_shell  # noqa: F401  (the console fixture)

YES = Decision(True)


@pytest.fixture
def programs(tmp_path):
    programs = Programs(tmp_path)
    programs.shown = []
    programs.notice = lambda template, fields: programs.shown.append(template.format(**fields))
    yield programs
    programs.close()


def alive(pid):
    if sys.platform == "win32":
        listing = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True)
        return str(pid).encode() in listing.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


async def until(condition, seconds=30):
    for _ in range(int(seconds / 0.05)):
        if condition():
            return True
        await asyncio.sleep(0.05)
    return False


# Background commands ------------------------------------------------------


@needs_commands
async def test_a_background_command_returns_at_once_and_its_end_is_reported(programs, tmp_path):
    start = call("run_command", command="sleep 0.5; echo finished", background=True, timeout=99999)
    agent, gateway, _events = make(tmp_path, start, "Done.", answers=[YES], programs=programs)
    await agent.run("go", model=MODEL, mode="auto")
    started = gateway.results()[0]
    assert "Started in the background" in started and "still running" in started
    job = programs.all[0]
    assert job.number == 1 and job.limit == BACKGROUND_SECONDS  # The limit is capped.
    await asyncio.wait_for(job.ended(), 30)
    assert job.result.returncode == 0 and "finished" in job.news()
    assert "Background command 1 ended: ended with exit code 0" in programs.shown


@needs_commands
async def test_ctrl_b_sends_the_running_command_to_the_background(programs, tmp_path):
    start = call("run_command", command="sleep 2; echo late")
    agent, gateway, _events = make(tmp_path, start, "Done.", answers=[YES], programs=programs)
    toolbox = agent.toolbox
    run = asyncio.ensure_future(agent.run("go", model=MODEL, mode="auto"))
    assert await until(lambda: bool(toolbox._foreground))
    assert toolbox.background_now() is True
    await run
    text = gateway.results()[0]
    assert "Still running in the background" in text
    job = programs.all[0]
    assert job.limit == BACKGROUND_SECONDS and job.detached
    assert toolbox.background_now() is False  # Nothing runs in the foreground now.
    await asyncio.wait_for(job.ended(), 30)
    assert job.result.returncode == 0 and "late" in job.news()


@needs_sandbox
async def test_a_background_command_keeps_the_sandbox(programs, tmp_path):
    start = call("run_command", command="echo made > made.txt; sleep 0.2", background=True)
    agent, _gateway, _events = make(tmp_path, start, "Done.", answers=[YES], programs=programs)
    await agent.run("go", model=MODEL, mode="ask")
    job = programs.all[0]
    await asyncio.wait_for(job.ended(), 30)
    assert "Operation not permitted" in job.result.output
    assert not (tmp_path / "made.txt").exists()


@needs_commands
async def test_stopping_a_background_command_ends_what_it_started(programs, tmp_path):
    start = call("run_command", command="sleep 300 & echo child $!; wait", background=True)
    agent, _gateway, _events = make(tmp_path, start, "Done.", answers=[YES], programs=programs)
    await agent.run("go", model=MODEL, mode="auto")
    job = programs.all[0]
    seen, child = "", None
    for _ in range(600):
        seen += job.news()
        if "child" in seen and seen.split("child")[1].split():
            child = int(seen.split("child")[1].split()[0])
            break
        await asyncio.sleep(0.05)
    assert child is not None and alive(child)
    await job.stop()
    assert not job.running and job.state == "stopped"
    for _ in range(60):
        if not alive(child):
            break
        await asyncio.sleep(0.05)
    assert not alive(child)


@needs_commands
async def test_a_turn_waits_for_a_test_run_in_the_background(programs, tmp_path):
    start = call("run_command", command="sleep 1; echo ok # pytest", background=True)
    agent, _gateway, _events = make(tmp_path, start, "Done.", answers=[YES], programs=programs)
    await agent.run("go", model=MODEL, mode="auto")
    job = programs.all[0]
    assert job.running
    await agent.toolbox.settle_tests()
    assert not job.running and job.result.returncode == 0


async def test_background_is_refused_when_programs_are_full(programs, tmp_path, monkeypatch):
    monkeypatch.setattr("anka.agent.programs.MAX_RUNNING", 0)
    start = call("run_command", command="echo hi", background=True)
    agent, gateway, _events = make(tmp_path, start, "Done.", answers=[YES], programs=programs)
    await agent.run("go", model=MODEL, mode="auto")
    assert "programs are running already" in gateway.results()[0]
    assert programs.all == []


def test_a_time_limit_can_be_a_function_read_again():
    limits = [5.0]
    assert seconds_of(3) == 3.0 and seconds_of(lambda: limits[0]) == 5.0
    limits[0] = 9.0
    assert seconds_of(lambda: limits[0]) == 9.0


# Leaving, and the context warning -----------------------------------------


def test_leaving_asks_once_when_programs_still_run(console_shell, monkeypatch):  # noqa: F811
    asked = []

    async def answer(title, options, *_rest):
        asked.append(title)
        return "no"

    monkeypatch.setattr(console_shell.screen, "choose_async", answer)
    asyncio.run(console_shell.programs.start("sleep 300"))
    asyncio.run(console_shell.handle("exit"))  # Stay: nothing is raised.
    assert asked == ["Programs still run and will stop. Leave?"]

    async def leave(*_args, **_kwargs):
        return "yes"

    monkeypatch.setattr(console_shell.screen, "choose_async", leave)
    with pytest.raises(ExitConsole):
        asyncio.run(console_shell.handle("exit"))
    console_shell.programs.close()


def test_the_context_warns_when_instruction_files_take_a_tenth(
    console_shell,  # noqa: F811
    monkeypatch,
):
    parts = SimpleNamespace(
        system=10,
        instructions=[("AGENTS.md", 30_000), ("CLAUDE.md", 5_000)],
        skills=0,
        tools=0,
        mcp=0,
        conversation=0,
        total=35_010,
    )
    monkeypatch.setattr(shell_module.context_view, "split", lambda _agent: parts)
    monkeypatch.setattr(console_shell.gateway, "context_window", lambda _model: 100_000)
    text = console_shell.run("/context")
    assert "take 35% of the window; the largest is AGENTS.md." in text
    parts.instructions = [("AGENTS.md", 500)]
    assert "of the window" not in console_shell.run("/context")


def test_a_user_command_with_an_ampersand_runs_in_the_background(console_shell):  # noqa: F811
    text = console_shell.run("!sleep 300 &")
    assert "Started in the background as program 1" in text
    assert console_shell.programs.running()[0].command == "sleep 300"
    console_shell.programs.close()


@needs_sandbox
async def test_a_request_waits_for_a_command_that_writes_and_undo_covers_it(programs, tmp_path):
    (tmp_path / "a.txt").write_text("old")
    start = call(
        "run_command", command="sleep 1; echo new > a.txt", access="write", background=True
    )
    agent, _gateway, _events = make(tmp_path, start, "Done.", answers=[YES], programs=programs)
    report = await agent.run("go", model=MODEL, mode="auto")
    assert (tmp_path / "a.txt").read_text().strip() == "new" and report.changed == ["a.txt"]
    assert not programs.running()
    agent.checkpoints.undo()
    assert (tmp_path / "a.txt").read_text() == "old"


@needs_sandbox
async def test_stopping_a_request_stops_the_command_that_writes(programs, tmp_path):
    start = call(
        "run_command", command="sleep 20; echo new > a.txt", access="write", background=True
    )
    agent, _gateway, _events = make(tmp_path, start, "Done.", answers=[YES], programs=programs)
    run = asyncio.ensure_future(agent.run("go", model=MODEL, mode="auto"))
    assert await until(lambda: bool(programs.running()))
    await asyncio.sleep(0.5)
    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run
    assert not programs.running() and not (tmp_path / "a.txt").exists()
