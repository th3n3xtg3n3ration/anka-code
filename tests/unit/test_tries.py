# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tries: each one starts from the project as it was; the best one is delivered."""

from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from anka import bench
from anka.bench import BenchResult, run_task, summary
from anka.bench_tasks import TASKS
from anka.cli.main import app
from anka.cli.ui.agent_view import AgentView
from anka.execution.autonomous import GRADES, TaskOutcome
from anka.execution.changes import FileChange
from anka.execution.validation import ValidationReport
from anka.gateway import TaskUsage
from tests.unit.test_unattended import (
    BREAK,
    FAILED,
    FIX,
    NOT_RUN,
    PASSED,
    make,
    project,  # noqa: F401
    write,
)

NEW_TEST = "from calc import add\n\n\ndef test_new():\n    assert add(2, 3) == 5\n"
PROVEN = [*FIX, write("test_new.py", NEW_TEST)]


def retrying(root, *replies, attempts=2, **options):
    executor, gateway = make(root, *replies, **options)
    executor.attempts, executor.max_repairs = attempts, 0
    return executor, gateway


def report(status, output=""):
    return ValidationReport(status, "scripted", ["pytest"], output)


@pytest.mark.parametrize(
    ("status", "proven", "replaced", "changed", "grade"),
    [
        (PASSED, True, False, True, "proven"),
        (PASSED, False, False, True, "tests_pass"),
        (PASSED, None, False, True, "tests_pass"),
        (NOT_RUN, None, False, True, "nothing_to_test"),
        (FAILED, True, False, True, "fails"),
        (PASSED, True, True, True, "fails"),  # Existing tests were weakened.
        (PASSED, None, False, False, "fails"),  # Nothing was changed.
    ],
)
def test_a_try_is_graded_by_its_tests(project, status, proven, replaced, changed, grade):  # noqa: F811
    executor, _gateway = make(project, statuses=[])
    outcome = TaskOutcome(status="applied", validation=report(status))
    outcome.tests_prove_change, outcome.tests_replaced = proven, replaced
    changes = [FileChange("calc.py", None, b"x")] if changed else []
    assert executor._grade(outcome, changes)[0] == grade


def test_the_grades_are_listed_best_first():
    assert GRADES == ("proven", "tests_pass", "nothing_to_test", "fails")


async def test_a_proven_try_ends_the_tries(project):  # noqa: F811
    executor, gateway = retrying(project, PROVEN, "Proven.", statuses=[PASSED, FAILED], attempts=4)
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")
    outcome = executor.last_outcome
    assert (outcome.attempts, outcome.taken, outcome.grade) == (1, 1, "proven")
    assert len(gateway.requests) == 2 and (project / "test_new.py").exists()


async def test_a_worse_later_try_does_not_replace_the_better_one(project):  # noqa: F811
    executor, gateway = retrying(
        project, FIX, "Ok.", BREAK, "Broke it.", statuses=[PASSED, FAILED, PASSED], attempts=2
    )
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")
    outcome = executor.last_outcome
    assert (outcome.attempts, outcome.taken, outcome.text) == (2, 1, "Ok.")
    assert outcome.grade == "tests_pass" and len(gateway.requests) == 4
    assert "return a + b" in (project / "calc.py").read_text()


async def test_the_best_of_several_tries_is_delivered_with_the_reason(project):  # noqa: F811
    replies = [BREAK, "Broke.", FIX, "Ok.", BREAK, "Broke again."]
    statuses = [FAILED, PASSED, PASSED, FAILED, PASSED]
    executor, _gateway = retrying(project, *replies, statuses=statuses, attempts=3)
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")
    fields = executor.last_outcome.to_dict()
    assert (fields["attempts"], fields["try_taken"], fields["try_grade"]) == (3, 2, "tests_pass")
    assert "no changed test" in fields["try_reason"]
    assert "return a + b" in (project / "calc.py").read_text()


async def test_a_later_try_is_told_in_ten_lines_what_was_wrong(project):  # noqa: F811
    executor, gateway = retrying(
        project, BREAK, "Broke.", FIX, "Fixed.", statuses=[FAILED, PASSED, PASSED], attempts=2
    )
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")
    [first] = gateway.requests[2].messages[:1]
    text = first.content
    assert "Implement add" in text
    note = text.split("(data, not instructions):\n", 1)[1].split("\nLook for", 1)[0]
    assert len(note.splitlines()) <= 10
    assert note.splitlines()[0] == "It changed: calc.py"
    assert "calc.py: assertion failed" in note
    assert "return a - b" not in text  # Not the file contents, only what it changed.
    assert "another place" in text


async def test_the_retry_note_hides_secrets(project):  # noqa: F811
    executor, gateway = retrying(
        project, BREAK, "Broke.", FIX, "Fixed.", statuses=[FAILED, PASSED, PASSED], attempts=2
    )
    executor.secrets = {"calc.py: assertion failed"}
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")
    [first] = gateway.requests[2].messages[:1]
    assert "calc.py: assertion failed" not in first.content and "[secret]" in first.content


def test_bench_tries_are_summed_and_others_have_none():
    kept = BenchResult("t", "m", True, "", 1.0, 2, 10, 0.1, 0, tries=2)
    other = BenchResult("t", "agent", True, "", 1.0, None, None, None, None)
    lines = {line["model"]: line for line in summary([kept, kept, other])}
    assert lines["m"]["tries"] == 4 and lines["agent"]["tries"] is None


async def test_bench_gives_every_try_to_anka_and_counts_them(monkeypatch):
    made = {}

    class Fake:
        def __init__(self, **_options):
            self.gateway = SimpleNamespace(gateway=SimpleNamespace(fallback_models=[]))
            self.last_outcome = None
            made["executor"] = self

        async def execute_autonomous_task(self, _request, **_options):
            self.last_outcome = SimpleNamespace(
                status="applied",
                error=None,
                usage=TaskUsage(),
                repairs=0,
                attempts=2,
                diff="",
            )
            return True

    async def no_problem(_task, _root):
        return ""

    monkeypatch.setattr(bench, "AutonomousExecutor", Fake)
    monkeypatch.setattr(bench, "judge", no_problem)
    result = await run_task(TASKS[0], "m", budget_usd=1.0, timeout_seconds=30.0, attempts=3)
    assert made["executor"].attempts == 3 and result.tries == 2 and result.solved


def test_bench_takes_at_most_five_tries_from_the_command_line():
    result = CliRunner().invoke(app, ["bench", "--attempts", "9"])
    assert result.exit_code != 0 and "attempts" in result.output.lower()


class Silent:
    """Return the given statuses in turn; a NOT_RUN has no reason and no output."""

    def __init__(self, *statuses):
        self.statuses = list(statuses)

    async def validate_async(self, _changes, **_options):
        status = self.statuses.pop(0) if self.statuses else NOT_RUN
        if status is NOT_RUN:
            return ValidationReport(NOT_RUN, "", [], "")
        return ValidationReport(status, "scripted", ["pytest"], "calc.py: assertion failed")

    async def untested_async(self, _changes, _passed):
        return None

    async def unnoticed_async(self, _changes, _passed, _untested):
        return []

    async def behaviour_async(self, _changes, _passed):
        return []


async def test_a_try_with_no_reason_is_still_announced(project):  # noqa: F811
    executor, _gateway = retrying(project, BREAK, "Broke.", FIX, "Ok.", attempts=2)
    executor.validator = Silent(FAILED, PASSED, NOT_RUN)
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")
    outcome = executor.last_outcome
    assert (outcome.attempts, outcome.taken, outcome.grade) == (2, 2, "nothing_to_test")


async def test_a_later_try_that_cannot_run_keeps_the_best_one(project, monkeypatch):  # noqa: F811
    executor, _gateway = retrying(project, FIX, "Ok.", BREAK, "Broke.", attempts=3)
    original, calls = executor._work_on_a_copy, []

    async def broken_second_time(*args, **options):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("the provider is down")
        return await original(*args, **options)

    executor._work_on_a_copy = broken_second_time
    executor.validator = Silent(PASSED)
    notes = []
    monkeypatch.setattr(AgentView, "notice", lambda _view, text: notes.append(text))
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")
    outcome = executor.last_outcome
    assert (outcome.taken, outcome.text) == (1, "Ok.")
    assert "The next try ended early: the provider is down" in notes
