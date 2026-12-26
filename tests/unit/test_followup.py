# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A request that builds on the task before it, applied or not."""

import os
import stat

import pytest

from anka.execution.changes import FileChange
from anka.execution.followup import LastTask, recall, remember
from anka.workspace import config_root
from tests.unit.test_unattended import (  # noqa: F401
    FIXED,
    OLD,
    PASSED,
    call,
    content,
    edit,
    make,
    project,
    write,
)

FIX = edit("return 0", "return a + b")
MORE = [write("new.py", "x = 1\n"), call("delete_file", path="test_calc.py")]
NEXT = edit("a + b", "b + a")


async def two(project, mode, between=lambda: None):  # noqa: F811
    first, _gateway = make(project, [*FIX, *MORE], "Added.", statuses=[PASSED] * 4)
    first.remembers = True
    assert await first.execute_autonomous_task("Implement add", mode), first.last_outcome.error
    between()
    second, gateway = make(project, NEXT, "Swapped.", statuses=[PASSED] * 4)
    second.remembers = True
    second.allow_test_changes = True
    done = await second.execute_autonomous_task("Swap them", mode, follow_up=True)
    return done, second.last_outcome, gateway


async def test_a_change_that_waits_is_continued(project):  # noqa: F811
    before = content(project)
    done, outcome, gateway = await two(project, "PlanOnly")
    assert done and content(project) == before
    # The result holds both, so it can be applied to the project as it is.
    assert outcome.files == ["calc.py", "new.py", "test_calc.py"]
    assert "+    return b + a" in outcome.diff and "-    return 0" in outcome.diff
    asked = gateway.requests[0].messages[0].content
    assert "The user asked: Implement add" in asked and "You answered: Added." in asked
    assert asked.rstrip().endswith("Swap them") or "Swap them" in asked
    assert recall(project).requests == ["Implement add", "Swap them"]


async def test_an_applied_change_is_continued_from_the_project(project):  # noqa: F811
    def apply():
        (project / "calc.py").write_text(FIXED, encoding="utf-8")
        (project / "new.py").write_text("x = 1\n", encoding="utf-8")
        (project / "test_calc.py").unlink()

    done, outcome, _gateway = await two(project, "PlanOnly", between=apply)
    assert done and outcome.files == ["calc.py"]


async def test_edits_of_the_user_are_never_mixed_up(project):  # noqa: F811
    def interfere():
        (project / "calc.py").write_text("mine\n", encoding="utf-8")

    done, outcome, gateway = await two(project, "PlanOnly", between=interfere)
    assert not done and "changed since the last task" in outcome.error
    assert (project / "calc.py").read_text(encoding="utf-8") == "mine\n" and not gateway.requests


async def test_without_an_earlier_task_nothing_is_guessed(project):  # noqa: F811
    executor, gateway = make(project, "Hi.")
    assert not await executor.execute_autonomous_task("And now?", follow_up=True)
    assert "no earlier task" in executor.last_outcome.error and not gateway.requests


async def test_an_applied_file_that_git_ignores_is_continued(project):  # noqa: F811
    first, _gateway = make(project, write("gen/b.py", "x = 1\n"), "Made.", statuses=[PASSED] * 4)
    first.remembers = True
    assert await first.execute_autonomous_task("Make it", "PlanOnly")
    (project / ".gitignore").write_text("gen/\n", encoding="utf-8")
    (project / "gen").mkdir()
    (project / "gen" / "b.py").write_bytes(b"x = 1\n")
    second, gateway = make(
        project, edit("x = 1", "x = 2", "gen/b.py"), "Changed.", statuses=[PASSED] * 4
    )
    done = await second.execute_autonomous_task("Two", "PlanOnly", follow_up=True)
    assert done and second.last_outcome.files == ["gen/b.py"], gateway.results()
    # Not applied yet, so the project still has the version before.
    more, _gateway = make(
        project, edit("x = 2", "x = 3", "gen/b.py"), "More.", statuses=[PASSED] * 4
    )
    changed = FileChange("gen/b.py", b"x = 1\n", b"x = 2\n")
    remember(project, LastTask(["Two"], "Changed.", [changed]))
    assert await more.execute_autonomous_task("Three", "PlanOnly", follow_up=True)
    assert "+x = 3" in more.last_outcome.diff, more.last_outcome.error
    (project / "gen" / "b.py").write_bytes(b"mine\n")
    third, gateway = make(project, "x")
    assert not await third.execute_autonomous_task("Three", follow_up=True)
    assert "changed since the last task" in third.last_outcome.error and not gateway.requests


def test_the_memory_is_private_and_checked(project):  # noqa: F811
    remember(project, LastTask(["x"], "y", [FileChange("../out", None, b"\0\xff")]))
    [folder] = (config_root() / "last-tasks").iterdir()
    place = folder / f"{recall(project).id}.json"
    assert sorted(item.name for item in folder.iterdir()) == sorted([place.name, "latest"])
    for item in folder.iterdir():
        assert os.name == "nt" or stat.S_IMODE(item.stat().st_mode) == 0o600
    assert recall(project).changes[0].after == b"\0\xff"
    with pytest.raises(RuntimeError, match="[Uu]nsafe|escapes"):
        recall(project).put_into(project)
    place.write_text("{", encoding="utf-8")
    with pytest.raises(RuntimeError, match="cannot be read"):
        recall(project)


async def test_only_the_named_task_is_continued(project):  # noqa: F811
    first, _gateway = make(project, "An answer.", statuses=[])
    first.remembers = True
    assert await first.execute_autonomous_task("One", "PlanOnly")
    named = first.last_outcome.to_dict()["task_id"]
    assert named and recall(project).id == named
    remember(project, LastTask(["From a terminal"], "Done.", []))
    second, gateway = make(project, "Never asked.", statuses=[])
    second.continues = "0123456789abcdef"
    assert not await second.execute_autonomous_task("Two", "PlanOnly", follow_up=True)
    assert "not among the recent tasks" in second.last_outcome.error and gateway.requests == []
    assert second.last_outcome.failure == "error"
    # Another task ran since, and the named one is continued all the same.
    second.continues = named
    assert await second.execute_autonomous_task("Two", "PlanOnly", follow_up=True)
    assert "The user asked: One" in gateway.requests[0].messages[0].content
