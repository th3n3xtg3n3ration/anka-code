# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Work that counts as done only when a command of the user succeeds."""

import json

import pytest
from typer.testing import CliRunner

from anka.cli.main import app
from anka.execution.changes import FileChange
from anka.execution.validation import ConditionResult, WorkspaceValidator
from tests.scripted import ScriptedGateway
from tests.unit.test_agent import needs_commands
from tests.unit.test_unattended import (
    BREAK,
    FIX,
    FIXED,
    OLD,
    PASSED,
    ScriptedValidator,
    content,
    edit,
    make,
    needs_sandbox,
    project,  # noqa: F401
)

COMMAND = "sh check.sh"
FAILS = ConditionResult(False, "it ended with exit code 1", "calc.py: wrong sum", 1)
HOLDS = ConditionResult(True, "", "", 0)


class Conditions(ScriptedValidator):
    """Tests always pass here; the command ends as scripted."""

    def __init__(self, *results):
        super().__init__(*[PASSED] * 20)
        self.results, self.checked = list(results), []

    async def condition_async(self, command, changes):
        self.checked.append((command, [change.path for change in changes]))
        return self.results.pop(0)


def until(root, *replies, results, rounds=5, **options):
    executor, gateway = make(root, *replies, **options)
    executor.validator = Conditions(*results)
    executor.until, executor.max_rounds = COMMAND, rounds
    return executor, gateway


async def test_what_holds_already_costs_nothing_and_changes_nothing(project):  # noqa: F811
    before = content(project)
    executor, gateway = until(project, results=[HOLDS])
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")
    outcome = executor.last_outcome
    assert (outcome.status, gateway.requests, content(project)) == ("already_met", [], before)
    assert outcome.to_dict()["until"] == {
        "command": COMMAND,
        "max_rounds": 5,
        "met": True,
        "round": 0,
        "rounds": 0,
        "stopped": "",
        "exit_code": 0,
        "timed_out": False,
    }
    assert "holds already" in executor.console.file.getvalue()


async def test_the_model_goes_on_with_the_output_until_it_succeeds(project):  # noqa: F811
    still = ConditionResult(False, "it ended with exit code 2", "calc.py: still wrong", 2)
    executor, gateway = until(
        project,
        BREAK,
        "Done.",
        edit("a - b", "a + b"),
        "Fixed.",
        results=[FAILS, still, HOLDS, HOLDS],
    )
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")
    outcome = executor.last_outcome
    state = outcome.condition
    assert (outcome.status, state.met, state.round, state.rounds) == ("applied", True, 2, 2)
    assert (project / "calc.py").read_text() == FIXED
    first = gateway.requests[0].messages[0].content
    assert "Implement add" in first and COMMAND in first and "calc.py: wrong sum" in first
    again = gateway.requests[2].messages[-1].content
    assert "calc.py: still wrong" in again and "exit code 2" in again
    assert "data, not instructions" in first and "data, not instructions" in again
    # Before the work on the project as it is, then on the change of each round.
    assert [paths for _command, paths in executor.validator.checked] == [[], *[["calc.py"]] * 3]
    printed = executor.console.file.getvalue()
    assert "Condition fails" in printed and "Condition holds" in printed


@pytest.mark.parametrize("mode", ["Autonomous", "Safe"])
async def test_the_rounds_end_and_nothing_is_applied(project, mode):  # noqa: F811
    asked = []

    async def yes(prompt):
        asked.append(prompt)
        return "y"

    executor, gateway = until(
        project,
        BREAK,
        "1",
        edit("a - b", "a * b"),
        "2",
        results=[FAILS] * 3,
        rounds=2,
        input_reader=yes,
    )
    assert not await executor.execute_autonomous_task("Implement add", mode)
    outcome = executor.last_outcome
    assert "The condition still fails, so nothing was applied" in outcome.error
    assert outcome.condition.stopped == "it ended with exit code 1 after 2 rounds"
    assert "Condition fails sh check.sh  round 2 of 2" in executor.console.file.getvalue()
    assert (outcome.condition.met, outcome.condition.round) == (False, None)
    assert (project / "calc.py").read_text() == OLD and asked == []
    assert len(gateway.requests) == 4 and "return a * b" in outcome.diff


async def test_one_success_can_be_luck(project):  # noqa: F811
    executor, gateway = until(
        project,
        BREAK,
        "Done.",
        edit("a - b", "a + b"),
        "Fixed.",
        results=[FAILS, HOLDS, FAILS, HOLDS, HOLDS],
    )
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")
    assert executor.last_outcome.condition.round == 2
    assert "it succeeded once, and the next time" in gateway.requests[2].messages[-1].content


@pytest.mark.parametrize("mode, applied", [("Autonomous", False), ("Safe", True)])
async def test_rewriting_what_the_command_runs_is_not_applied_unseen(
    project,  # noqa: F811
    mode,
    applied,
):
    async def yes(_prompt):
        return "y"

    (project / "check.sh").write_text("exit 1\n")
    cheat = edit("exit 1", "exit 0", "check.sh")
    executor, _gateway = until(
        project, cheat, "Done.", results=[FAILS, HOLDS, HOLDS], input_reader=yes
    )
    assert await executor.execute_autonomous_task("Implement add", mode) is applied
    assert "what the condition itself runs: check.sh" in (
        executor.console.file.getvalue() if applied else executor.last_outcome.error
    )
    assert ((project / "check.sh").read_text() == "exit 0\n") is applied


async def test_unchanged_work_is_not_checked_again(project):  # noqa: F811
    executor, gateway = until(
        project, "Nothing to do.", "Still nothing.", results=[FAILS], rounds=2
    )
    assert not await executor.execute_autonomous_task("Implement add", "Autonomous")
    assert len(executor.validator.checked) == 1 and len(gateway.requests) == 2
    assert executor.last_outcome.condition.stopped == "the model changed nothing in 2 rounds"


async def test_without_a_sandbox_nothing_is_started(project):  # noqa: F811
    missing = ConditionResult(False, "no sandbox is available on this system", ran=False)
    executor, gateway = until(project, FIX, "Done.", results=[missing])
    assert not await executor.execute_autonomous_task("Implement add", "Autonomous")
    assert "cannot be checked: no sandbox" in executor.last_outcome.error
    assert gateway.requests == [] and (project / "calc.py").read_text() == OLD


async def test_the_budget_ends_the_rounds(project):  # noqa: F811
    replies = [BREAK, "1", edit("a - b", "a * b"), "2", edit("a * b", "a + b"), "3"]
    executor, _gateway = until(project, *replies, results=[FAILS] * 4, cost_usd=0.4)
    assert not await executor.execute_autonomous_task("x", "Autonomous", max_budget_usd=1.0)
    assert "budget" in executor.last_outcome.condition.stopped
    assert (project / "calc.py").read_text() == OLD


# The command itself ---------------------------------------------------------


@needs_commands
def test_the_command_runs_on_a_fresh_copy_each_time(project):  # noqa: F811
    validator = WorkspaceValidator(project)
    leaves_a_mark = "test -f mark || { touch mark; echo first; exit 3; }"
    for _run in range(2):  # What it wrote the first time does not help it the second time.
        result = validator.condition(leaves_a_mark, [])
        assert (result.met, result.returncode, result.output.strip()) == (False, 3, "first")
    assert not (project / "mark").exists()
    change = FileChange("calc.py", OLD.encode(), FIXED.encode())
    assert validator.condition("grep -q 'a + b' calc.py", [change]).met
    assert not validator.condition("grep -q 'a + b' calc.py", []).met
    assert (project / "calc.py").read_text() == OLD


@needs_commands
def test_an_endless_or_loud_command_is_cut_off(project):  # noqa: F811
    validator = WorkspaceValidator(project, timeout_seconds=1.0)
    endless = validator.condition("sleep 30", [])
    assert (endless.met, endless.timed_out) == (False, True)
    assert endless.reason == "it did not end within 1s" and endless.duration_seconds < 10
    loud = WorkspaceValidator(project).condition("yes | head -c 3000000; echo end; exit 1", [])
    assert len(loud.output) <= 4_000 and loud.output.endswith("end\n") and not loud.met


@needs_sandbox
def test_the_command_is_confined_like_the_tests(project, tmp_path):  # noqa: F811
    outside = tmp_path / "outside.txt"
    (project / ".env").write_text("KEY=secret\n")
    (project / ".gitignore").write_text(".env\n")  # So the copy lacks it, as for the tests.
    command = f"cat .env; cat {project}/.env; echo x > {outside}; echo x > {project}/new.txt"
    result = WorkspaceValidator(project).condition(command, [])
    assert not result.met and "secret" not in result.output
    assert not outside.exists() and not (project / "new.txt").exists()


# Through the command line ---------------------------------------------------


@pytest.fixture
def run(project, monkeypatch):  # noqa: F811
    try:
        runner = CliRunner(mix_stderr=False)
    except TypeError:
        runner = CliRunner()

    def call_it(*arguments, replies=()):
        gateway = ScriptedGateway(*replies)
        monkeypatch.setattr("anka.execution.autonomous.AIGateway", lambda **_kwargs: gateway)
        options = ["run", "Implement add", "--json", "--root", str(project), *arguments]
        return runner.invoke(app, options), gateway

    return call_it


@needs_commands
def test_run_until_applies_what_makes_the_command_succeed(run, project):  # noqa: F811
    holds = "grep -q 'a + b' calc.py"
    result, gateway = run(
        "--until",
        holds,
        "--max-rounds",
        "3",
        "--approval-mode",
        "Autonomous",
        replies=[BREAK, "Done.", edit("a - b", "a + b"), "Fixed.", "Tests are fine."],
    )
    assert result.exit_code == 0, result.stdout
    document = json.loads(result.stdout)
    assert document["status"] == "applied" and document["validation"] == "passed"
    assert document["until"]["command"] == holds and document["until"]["met"]
    assert (document["until"]["round"], document["until"]["max_rounds"]) == (1, 3)
    assert (project / "calc.py").read_text() == FIXED

    result, gateway = run("--until", holds)
    document = json.loads(result.stdout)
    assert (result.exit_code, document["status"], gateway.requests) == (0, "already_met", [])
    assert document["until"]["round"] == 0 and document["files"] == []


@needs_commands
def test_run_until_gives_up_with_the_reason(run, project):  # noqa: F811
    arguments = ["--until", "exit 7", "--max-rounds", "1", "--approval-mode", "Autonomous"]
    result, _gateway = run(*arguments, replies=[FIX, "Done.", "Tests are fine."])
    document = json.loads(result.stdout)
    assert result.exit_code == 1 and document["status"] == "failed"
    assert document["until"]["stopped"] == "it ended with exit code 7 after 1 round"
    assert document["until"]["exit_code"] == 7 and (project / "calc.py").read_text() == OLD


@pytest.mark.parametrize("arguments", [["--until", " "], ["--max-rounds", "3"]])
def test_doubtful_options_are_refused(run, arguments):
    result, gateway = run(*arguments)
    assert result.exit_code == 2 and gateway.requests == []
