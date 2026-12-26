# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""New attempts after a failure, and tasks that meet when they are applied."""

import asyncio
import re

from anka.cli.ui.style import make_console
from anka.cli.ui.task_view import SideBySide
from anka.execution.lane import Lane
from anka.execution.validation import ValidationReport
from tests.scripted import call
from tests.unit.test_unattended import (
    BREAK,
    FAILED,
    FIX,
    NOT_RUN,
    OLD,
    PASSED,
    ScriptedValidator,
    make,
    project,  # noqa: F401
    write,
)

# Repairs are not what is tested here.
FAILS = [FAILED, PASSED]  # The change fails; the project as it was passes.


def retrying(root, *replies, attempts=2, retry_model="", **options):
    executor, gateway = make(root, *replies, **options)
    executor.attempts, executor.retry_model, executor.max_repairs = attempts, retry_model, 0
    return executor, gateway


async def test_a_failed_attempt_is_followed_by_a_fresh_one(project):  # noqa: F811
    executor, gateway = retrying(
        project, BREAK, "Done.", FIX, "Better.", statuses=[*FAILS, PASSED], retry_model="strong"
    )
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")
    outcome = executor.last_outcome
    assert (outcome.attempts, outcome.text, outcome.status) == (2, "Better.", "applied")
    assert "return a + b" in (project / "calc.py").read_text()
    models = [request.model_name for request in gateway.requests]
    assert models == ["scripted", "scripted", "strong", "strong"]
    [first] = gateway.requests[2].messages[:1]
    assert "Implement add" in first.content and "calc.py: assertion failed" in first.content
    assert outcome.usage.requests == 4  # Every attempt counts against the budget.


async def test_when_every_try_fails_the_first_is_the_one_kept(project):  # noqa: F811
    executor, _gateway = retrying(project, *[BREAK, "Done."] * 3, statuses=FAILS * 3, attempts=3)
    assert not await executor.execute_autonomous_task("Implement add", "Autonomous")
    assert executor.last_outcome.attempts == 3 and "Tests failed" in executor.last_outcome.error
    assert executor.last_outcome.taken == 1
    assert (project / "calc.py").read_text() == OLD


async def test_a_model_that_gives_up_or_does_nothing_gets_another_attempt(project):  # noqa: F811
    again = call("read_file", path="calc.py")
    executor, _gateway = retrying(
        project, *[again] * 6, "Nothing to do.", FIX, "Done.", statuses=[PASSED], attempts=3
    )
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")
    # The first try stops, the second changes nothing; the third is the one kept.
    assert (executor.last_outcome.attempts, executor.last_outcome.taken) == (3, 3)


async def test_an_untestable_change_needs_no_other_try(project):  # noqa: F811
    executor, gateway = retrying(project, FIX, "Done.", statuses=[NOT_RUN], attempts=2)
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")
    assert executor.last_outcome.attempts == 1 and len(gateway.requests) == 2


async def test_the_budget_covers_all_attempts(project):  # noqa: F811
    executor, _gateway = retrying(
        project, *[BREAK, "Done."] * 3, statuses=FAILS * 3, attempts=3, cost_usd=0.4
    )
    assert not await executor.execute_autonomous_task("x", "Autonomous", max_budget_usd=1.0)
    assert "budget exceeded" in executor.last_outcome.error


# Side by side --------------------------------------------------------------


class Meeting:
    """Let another task be applied while this one is being tested."""

    def __init__(self, other, *statuses):
        self.other, self.statuses, self.tested = other, list(statuses), []

    async def validate_async(self, changes, **_options):
        self.tested.append([change.path for change in changes])
        if len(self.tested) == 1:
            await self.other.execute_autonomous_task("Other", "Autonomous")
        return ValidationReport(self.statuses.pop(0), "scripted", ["pytest"], "no")

    async def untested_async(self, _changes, _passed):
        return None

    async def unnoticed_async(self, _changes, _passed, _untested):
        return []

    async def behaviour_async(self, _changes, _passed):
        return []


def pair(root, others_change, replies, statuses):
    lane = Lane()
    other, _gateway = make(root, others_change, "Ok.", statuses=[PASSED], lane=lane)
    mine, gateway = make(root, *replies, statuses=[], lane=lane)
    mine.validator = Meeting(other, *statuses)
    return mine, other, gateway


async def test_a_change_is_tested_again_together_with_the_other(project):  # noqa: F811
    mine, other, gateway = pair(project, write("b.py", "x = 1\n"), [FIX, "Ok."], [PASSED] * 2)
    assert await mine.execute_autonomous_task("Implement add", "Autonomous")
    assert other.last_outcome.status == "applied" and len(mine.validator.tested) == 2
    assert len(gateway.requests) == 2 and (project / "b.py").exists()


async def test_changes_that_only_pass_alone_are_not_combined(project):  # noqa: F811
    mine, _other, gateway = pair(
        project,
        write("b.py", "x = 1\n"),
        [FIX, "Ok.", FIX, "Fits now."],
        [PASSED, FAILED, PASSED],
    )
    assert await mine.execute_autonomous_task("Implement add", "Autonomous")
    assert mine.last_outcome.text == "Fits now." and len(gateway.requests) == 4


async def test_the_slower_of_two_starts_again_from_the_new_state(project):  # noqa: F811
    theirs = [call("read_file", path="calc.py"), write("calc.py", OLD + "\n\nTHEIRS = 1\n")]
    mine, _other, _gateway = pair(project, theirs, [FIX, "Ok.", FIX, "Again."], [PASSED] * 3)
    assert await mine.execute_autonomous_task("Implement add", "Autonomous")
    text = (project / "calc.py").read_text()
    assert "THEIRS" in text and "return a + b" in text


async def test_the_users_own_edit_is_never_worked_around(project):  # noqa: F811
    executor, gateway = make(project, FIX, "Ok.", FIX, "Again.", statuses=[])

    class Edited(ScriptedValidator):
        async def validate_async(self, changes, **_options):
            (project / "calc.py").write_text("mine\n", encoding="utf-8")
            return await super().validate_async(changes)

    executor.validator = Edited(PASSED)
    assert not await executor.execute_autonomous_task("Implement add", "Autonomous")
    assert "changed while the task was running" in executor.last_outcome.error
    assert (project / "calc.py").read_text() == "mine\n" and len(gateway.requests) == 2


async def test_parallel_output_is_shown_task_by_task(project, tmp_path):  # noqa: F811
    from io import StringIO

    from anka.execution.worker import TaskWorker
    from anka.kernel.store import TaskStore

    store, lane = TaskStore(tmp_path / "tasks.db"), Lane()
    shown = SideBySide(make_console(StringIO()))
    for name in ("first", "second"):
        store.submit(project, f"write {name}")
    names = iter(("first", "second"))

    def factory():
        name = next(names)

        executor, _gateway = make(
            project, write(f"{name}.py", "x = 1\n"), f"{name} is written.", statuses=[PASSED] * 2
        )
        executor.lane, executor.live = lane, False
        executor.console = executor.view.console = shown.console_for_one()
        return executor

    worker = TaskWorker(
        store,
        project,
        factory,
        on_started=shown.started,
        on_finished=shown.finished,
        parallel=2,
    )
    running = asyncio.ensure_future(worker.run())
    await asyncio.sleep(0)
    await running
    assert worker.completed == 2 and (project / "first.py").exists()
    text = re.sub(r"\x1b\[[0-9;]*m", "", shown.console.file.getvalue())
    ends = [text.rindex("write first"), text.rindex("write second")]
    said = [text.index("first is written."), text.index("second is written.")]
    # Each task's steps follow its own title.
    assert (ends[0] < said[0] < ends[1] < said[1]) or (ends[1] < said[1] < ends[0] < said[0])
    assert shown.render() is None
