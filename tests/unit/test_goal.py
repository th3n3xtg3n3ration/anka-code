# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Goal mode: /goal keeps working until a command of the user succeeds."""

import asyncio
import sqlite3
import sys

import pytest
from typer.testing import CliRunner

from anka.agent.engine import TurnReport
from anka.agent.goal import Goal, describe_goal, parse_goal, run_goal
from anka.cli.main import app
from anka.execution.autonomous import TaskOutcome, started_by_command
from anka.execution.validation import ConditionResult
from anka.execution.worker import TaskWorker
from anka.gateway import TaskUsage
from anka.kernel import store as store_module
from anka.kernel.store import TaskStore
from tests.plain_output import unstyle
from tests.unit.test_console import console_shell  # noqa: F401

COMMAND = "sh check.sh"
FAILS = ConditionResult(False, "it ended with exit code 1", "calc.py: wrong sum", 1)
HOLDS = ConditionResult(True, "", "", 0)
NOT_RUN = ConditionResult(False, "no sandbox is available on this system", ran=False)


def turn(*changed, cost=0.0, status="done"):
    return TurnReport(status=status, changed=list(changed), usage=TaskUsage(cost_usd=cost))


class Scripted:
    """Turns and checks that happen in the order given; what was asked is recorded."""

    def __init__(self, turns, checks):
        self.turns, self.checks = list(turns), list(checks)
        self.requests, self.said = [], []

    async def work(self, request, typed):
        self.requests.append((request, typed))
        return self.turns.pop(0)

    async def check(self, command):
        assert command == COMMAND
        return self.checks.pop(0)

    def say(self, text):
        self.said.append(text)


def goal_with(**options):
    return Goal(COMMAND, **{"budget_usd": 5.0, **options})


def run(goal, scripted):
    asyncio.run(run_goal(goal, scripted.work, scripted.check, scripted.say))
    return goal


def test_parse_goal_splits_the_command_from_the_task():
    assert parse_goal("pytest -q -- fix the parser") == ("pytest -q", "fix the parser")
    assert parse_goal("sh check.sh") == ("sh check.sh", "")


def test_the_goal_is_met_when_the_command_succeeds_after_work():
    scripted = Scripted([turn("calc.py"), turn("calc.py")], [FAILS, HOLDS])
    goal = run(goal_with(task="Fix add"), scripted)
    assert (goal.met, goal.finished, goal.turns, goal.stopped) == (True, True, 2, "")
    assert scripted.requests[0][1] == "Fix add"
    # The output of the failing command is what the model is asked to go on with.
    assert "calc.py: wrong sum" in scripted.requests[1][0]
    assert scripted.requests[1][1] == ""  # Not typed by the user, so no files are attached.
    assert "Goal met after 2 turns." in scripted.said


@pytest.mark.parametrize(
    "turns, checks, idle, stopped",
    [
        ([turn(), turn()], [FAILS, FAILS], 2, "two turns in a row changed no file"),
        ([turn("a.py"), turn("a.py")], [FAILS, FAILS], 0, "the round limit was reached"),
    ],
)
def test_idle_turns_and_the_round_limit_end_the_goal(turns, checks, idle, stopped):
    goal = run(goal_with(max_turns=2 if idle == 0 else 10), Scripted(turns, checks))
    assert not goal.met and goal.finished
    assert goal.stopped == stopped and goal.idle == idle


def test_the_budget_ends_the_goal():
    goal = run(goal_with(budget_usd=1.0), Scripted([turn("a.py", cost=0.6)] * 2, [FAILS] * 2))
    assert goal.stopped == "the budget is used up" and goal.turns == 2


@pytest.mark.parametrize(
    "status, stopped",
    [
        ("declined", "the user declined an action"),
        ("stopped", "the agent stopped"),
        ("refused", "a hook refused the request"),
    ],
)
def test_a_declined_approval_or_a_refusal_ends_at_once(status, stopped):
    scripted = Scripted([turn("a.py", status=status)], [])  # No check may run.
    goal = run(goal_with(), scripted)
    assert goal.stopped == stopped and goal.turns == 1 and goal.finished


def test_a_command_that_cannot_run_ends_the_goal():
    goal = run(goal_with(), Scripted([turn("a.py")], [NOT_RUN]))
    assert not goal.met and "cannot be checked" in goal.stopped


def test_a_pass_from_a_rewritten_script_does_not_count():
    # The command runs sh check.sh, and the work rewrote check.sh: that pass proves nothing.
    scripted = Scripted([turn("check.sh"), turn(), turn()], [HOLDS, FAILS, FAILS])
    goal = run(goal_with(), scripted)
    assert not goal.met and goal.stopped == "two turns in a row changed no file"
    assert goal.last == "it ended with exit code 1"


def test_escape_marks_the_goal_stopped_and_passes_the_cancel_on():
    class Interrupted(Scripted):
        async def work(self, request, typed):
            raise asyncio.CancelledError

    goal = goal_with()
    with pytest.raises(asyncio.CancelledError):
        run(goal, Interrupted([], []))
    assert goal.finished and goal.stopped == "stopped with Esc" and not goal.met


def test_state_is_shown_for_the_last_goal():
    assert describe_goal(None) == ["No goal. Set one with /goal <command> [-- task]."]
    goal = run(goal_with(), Scripted([turn("a.py")], [HOLDS]))
    lines = describe_goal(goal)
    assert lines[0] == f"Goal: {COMMAND}" and "Status: met" in lines


def test_started_by_command_names_only_scripts_the_command_runs():
    assert started_by_command("sh check.sh", ["check.sh", "calc.py"]) == ["check.sh"]
    assert started_by_command("grep x app.py", ["app.py"]) == []


def test_goal_in_the_console_runs_turns_until_the_command_passes(console_shell, monkeypatch):  # noqa: F811
    shell = console_shell
    sent, checks = [], [FAILS, HOLDS]

    async def run_agent(text, mode="", typed=None):
        sent.append((text, typed))
        return turn("made.py")

    async def condition_async(command, changes):
        assert (command, changes) == (COMMAND, [])
        return checks.pop(0)

    monkeypatch.setattr(shell, "_run_agent", run_agent)
    monkeypatch.setattr(shell.validator, "condition_async", condition_async)
    printed = shell.run(f"/goal {COMMAND} -- make the sum right")
    assert "Goal set: sh check.sh" in printed and "Goal met after 2 turns." in printed
    assert sent[0][1] == "make the sum right"
    assert "calc.py: wrong sum" in sent[1][0]
    assert "Status: met" in shell.run("/goal")
    assert "Goal cleared." in shell.run("/goal clear")
    assert "No goal." in shell.run("/goal")


@pytest.mark.parametrize("typed", ["/goal --", "/goal -- fix"])
def test_goal_needs_a_command(console_shell, typed):  # noqa: F811
    with pytest.raises(RuntimeError, match="Usage"):
        console_shell.run(typed)
    assert console_shell.goal is None


def test_queued_task_keeps_its_until_and_old_databases_open(tmp_path):
    path = tmp_path / "tasks.db"
    # A database as an older Anka made it: no column for --until, and a task in it.
    old = sqlite3.connect(path)
    old.executescript(store_module.SCHEMA)
    old.execute(
        "INSERT INTO tasks (id, workspace, description, budget_usd, approval_mode, status,"
        " created_at) VALUES ('task-old', ?, 'Old task', 5, 'Autonomous', 'queued', 1)",
        (str(tmp_path),),
    )
    old.commit()
    old.close()

    store = TaskStore(path)
    assert [record.until for record in store.list(tmp_path)] == [""]
    TaskStore(path)  # Opening it again changes nothing.
    queued = store.submit(tmp_path, "Fix add", until="  sh check.sh ")
    plain = store.submit(tmp_path, "Plain")
    assert store.get(queued.id).until == "sh check.sh"
    assert store.get(plain.id).until == "" and store.get("task-old").description == "Old task"


async def test_the_worker_gives_the_queued_task_its_command(tmp_path):
    store = TaskStore(tmp_path / "tasks.db")
    store.submit(tmp_path, "Fix add", until=COMMAND)
    seen = []

    class Recording:
        until = ""
        last_outcome = TaskOutcome(status="applied")

        async def execute_autonomous_task(self, description, approval_mode, max_budget_usd):
            seen.append(self.until)
            return True

    await TaskWorker(store, tmp_path, Recording).run()
    assert seen == [COMMAND]


def test_queue_add_takes_until_but_not_with_every(tmp_path, monkeypatch):
    # The package also has a function called main, so the module comes from sys.modules.
    cli_module = sys.modules["anka.cli.main"]
    monkeypatch.setattr(cli_module, "TaskStore", lambda: TaskStore(tmp_path / "tasks.db"))
    refused = CliRunner().invoke(app, ["queue", "add", "--every", "1d", "--until", COMMAND, "x"])
    # GitHub's runners color this message, and the colors split the flag's name.
    assert refused.exit_code != 0
    assert "--until cannot be combined" in unstyle(refused.output)
    added = CliRunner().invoke(
        app, ["queue", "add", "--until", COMMAND, "Fix add", "--root", str(tmp_path)]
    )
    assert added.exit_code == 0, added.output
    assert TaskStore(tmp_path / "tasks.db").list(tmp_path)[0].until == COMMAND


def test_a_goal_met_with_changed_tests_says_so():
    from types import SimpleNamespace

    from anka.execution.validation import ConditionResult

    said = []

    async def work(_request, _typed):
        usage = SimpleNamespace(cost_usd=0.0)
        return SimpleNamespace(status="done", changed=["app.py", "tests/test_app.py"], usage=usage)

    async def check(_command):
        return ConditionResult(True, "")

    asyncio.run(run_goal(Goal("pytest"), work, check, said.append))
    assert any("tests/test_app.py" in line and "app.py," not in line for line in said)
