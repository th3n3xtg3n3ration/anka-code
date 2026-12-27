# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""edit_files: several files in one step, all or none, one undo; a refusal takes back what was written."""

from unittest import mock

from anka.agent.hooks import Hooks
from anka.agent.profile import wanted_tools
from anka.agent.tools import Toolbox
from tests.scripted import MODEL, call
from tests.unit.test_agent import (  # noqa: F401  (the fixture)
    NO,
    YES,
    Decision,
    make,
    needs_commands,
    project,
)

EACH = Decision(False, each=True)

TOTAL = "def total(items):\n    return 0\n"
TESTS = "from cart import total\n"


def two_files(project):  # noqa: F811
    (project / "cart.py").write_text(TOTAL, encoding="utf-8")
    (project / "tests" / "test_cart.py").write_text(TESTS, encoding="utf-8")


def pair(cart_edit="return sum(items)", test_edit="from cart import total_price"):
    return [
        {"path": "cart.py", "edits": [{"old_text": "return 0", "new_text": cart_edit}]},
        {
            "path": "tests/test_cart.py",
            "edits": [{"old_text": "import total", "new_text": test_edit}],
        },
    ]


async def test_several_files_change_in_one_step(project):  # noqa: F811
    two_files(project)
    agent, _gateway, _events = make(
        project, call("edit_files", files=pair()), "Done.", answers=[YES, YES]
    )
    report = await agent.run("fix both", model=MODEL)
    assert sorted(report.changed) == ["cart.py", "tests/test_cart.py"]
    assert (project / "cart.py").read_text(encoding="utf-8").endswith("return sum(items)\n")
    assert "import total_price" in (project / "tests" / "test_cart.py").read_text(encoding="utf-8")


async def test_one_failing_file_changes_nothing(project):  # noqa: F811
    two_files(project)
    files = pair()
    files[1]["edits"] = [{"old_text": "no such text", "new_text": "x"}]
    agent, gateway, _events = make(project, call("edit_files", files=files), "Done.", answers=[YES])
    report = await agent.run("fix both", model=MODEL)
    assert report.changed == []
    assert (project / "cart.py").read_text(encoding="utf-8") == TOTAL
    assert (project / "tests" / "test_cart.py").read_text(encoding="utf-8") == TESTS
    failed = gateway.results()[0]
    assert "nothing was changed" in failed and "tests/test_cart.py" in failed


async def test_a_refusal_on_the_second_file_takes_back_the_first(project):  # noqa: F811
    two_files(project)
    agent, gateway, _events = make(
        project,
        call("edit_files", files=pair()),
        "Done.",
        answers=[EACH, YES, Decision(False, reason="not the test file")],
    )
    report = await agent.run("fix both", model=MODEL)
    assert report.changed == []
    assert (project / "cart.py").read_text(encoding="utf-8") == TOTAL
    assert (project / "tests" / "test_cart.py").read_text(encoding="utf-8") == TESTS
    assert "No file was changed" in gateway.results()[0]


async def test_an_error_while_writing_takes_back_the_first(project):  # noqa: F811
    two_files(project)
    real = Toolbox._change

    async def broken(self, relative, *args, **kwargs):
        if relative == "tests/test_cart.py":
            raise OSError("disk full")
        return await real(self, relative, *args, **kwargs)

    agent, _gateway, _events = make(
        project, call("edit_files", files=pair()), "Done.", answers=[YES, YES]
    )
    with mock.patch.object(Toolbox, "_change", broken):
        report = await agent.run("fix both", model=MODEL)
    assert report.changed == []
    assert (project / "cart.py").read_text(encoding="utf-8") == TOTAL


async def test_the_same_file_twice_is_refused(project):  # noqa: F811
    two_files(project)
    files = [pair()[0], pair()[0]]
    agent, gateway, _events = make(project, call("edit_files", files=files), "Done.")
    report = await agent.run("fix it", model=MODEL)
    assert report.changed == []
    assert "in the list twice" in gateway.results()[0]
    assert (project / "cart.py").read_text(encoding="utf-8") == TOTAL


async def test_a_path_outside_the_project_is_refused(project):  # noqa: F811
    two_files(project)
    files = [{"path": "../outside.py", "edits": [{"old_text": "a", "new_text": "b"}]}]
    agent, gateway, _events = make(project, call("edit_files", files=files), "Done.")
    report = await agent.run("fix it", model=MODEL)
    assert report.changed == []
    assert "outside" in gateway.results()[0].lower() or "Error" in gateway.results()[0]


async def test_a_notebook_is_left_to_edit_file(project):  # noqa: F811
    (project / "nb.ipynb").write_text('{"cells": [], "nbformat": 4}', encoding="utf-8")
    files = [{"path": "nb.ipynb", "edits": [{"old_text": "cells", "new_text": "x"}]}]
    agent, gateway, _events = make(project, call("edit_files", files=files), "Done.")
    report = await agent.run("fix it", model=MODEL)
    assert report.changed == []
    assert "change its cells with edit_file" in gateway.results()[0]


async def test_an_empty_list_is_an_error(project):  # noqa: F811
    two_files(project)
    agent, gateway, _events = make(project, call("edit_files", files=[]), "Done.")
    await agent.run("fix it", model=MODEL)
    assert "files must be a list" in gateway.results()[0]


def test_the_tool_is_offered_only_when_the_request_speaks_of_files():
    assert "edit_files" in wanted_tools("change several files to use the new name", "write")
    assert "edit_files" in wanted_tools("dosyaların hepsini düzelt", "write")
    assert "edit_files" not in wanted_tools("fix the total function", "write")


@needs_commands
async def test_a_hook_on_one_file_stops_the_whole_change(project):  # noqa: F811
    # A user's hook for edit_file runs for each file of edit_files, so it can stop the whole step.
    two_files(project)
    hooks = Hooks(
        {"edit_file": "grep -q test_cart && { echo 'tests are kept'; exit 2; } || exit 0"}
    )
    agent, gateway, _events = make(project, call("edit_files", files=pair()), "Done.", hooks=hooks)
    report = await agent.run("fix both", model=MODEL)
    assert report.changed == []
    assert (project / "cart.py").read_text(encoding="utf-8") == TOTAL
    assert "tests are kept" in gateway.results()[0]


async def test_one_question_shows_every_file_of_the_step(project):  # noqa: F811
    two_files(project)
    agent, _gateway, events = make(
        project, call("edit_files", files=pair()), "Done.", answers=[YES]
    )
    report = await agent.run("fix both", model=MODEL, mode="ask")
    assert sorted(report.changed) == ["cart.py", "tests/test_cart.py"]
    assert len(events.asked) == 1
    assert [change.path for change in events.asked[0].changes] == ["cart.py", "tests/test_cart.py"]


async def test_a_no_to_the_step_writes_nothing_and_asks_once(project):  # noqa: F811
    two_files(project)
    agent, _gateway, events = make(project, call("edit_files", files=pair()), "Done.", answers=[NO])
    report = await agent.run("fix both", model=MODEL, mode="ask")
    assert report.changed == [] and len(events.asked) == 1
    assert (project / "cart.py").read_text(encoding="utf-8") == TOTAL


async def test_ask_each_file_then_each_answer_counts(project):  # noqa: F811
    two_files(project)
    agent, _gateway, events = make(
        project, call("edit_files", files=pair()), "Done.", answers=[EACH, YES, YES]
    )
    report = await agent.run("fix both", model=MODEL, mode="ask")
    assert sorted(report.changed) == ["cart.py", "tests/test_cart.py"]
    assert len(events.asked) == 3


async def test_auto_mode_asks_nothing_for_the_step(project):  # noqa: F811
    two_files(project)
    agent, _gateway, events = make(project, call("edit_files", files=pair()), "Done.")
    report = await agent.run("fix both", model=MODEL, mode="auto")
    assert sorted(report.changed) == ["cart.py", "tests/test_cart.py"] and events.asked == []


async def test_a_deny_rule_on_one_file_refuses_the_whole_step(project):  # noqa: F811
    from anka.agent.policy import Verdict

    two_files(project)
    agent, gateway, events = make(project, call("edit_files", files=pair()), "Done.")
    real = agent.toolbox.policy.edit

    def deny_tests(relative):
        if relative.startswith("tests/"):
            return Verdict(level="deny", why="tests are kept")
        return real(relative)

    with mock.patch.object(agent.toolbox.policy, "edit", deny_tests):
        report = await agent.run("fix both", model=MODEL, mode="ask")
    assert report.changed == [] and events.asked == []
    assert (project / "cart.py").read_text(encoding="utf-8") == TOTAL


async def test_a_file_changed_while_the_step_is_asked_is_not_overwritten(project):  # noqa: F811
    two_files(project)
    agent, _gateway, _events = make(
        project, call("edit_files", files=pair()), "Done.", answers=[YES]
    )
    real = agent.toolbox._approve

    async def edited_meanwhile(request):
        (project / "cart.py").write_text("# the user typed here\n", encoding="utf-8")
        return await real(request)

    with mock.patch.object(agent.toolbox, "_approve", edited_meanwhile):
        report = await agent.run("fix both", model=MODEL, mode="ask")
    assert report.changed == []
    assert (project / "cart.py").read_text(encoding="utf-8") == "# the user typed here\n"
