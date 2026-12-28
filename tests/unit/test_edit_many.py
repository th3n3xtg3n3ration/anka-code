# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""edit_file: a change that is in the file already is not a failure; several edits go together."""

import pytest

from anka.agent.edits import AlreadyThere, edited, edited_all
from anka.conversation.tools import ToolError
from tests.scripted import MODEL, call
from tests.unit.test_agent import YES, make, project  # noqa: F401  (the fixture)

TOTAL = "def total(items):\n    return 0\n"


def test_a_change_already_in_the_file_is_reported_not_failed():
    line = "    return sum(item.price for item in items)"
    with pytest.raises(AlreadyThere, match="already at lines 2-2"):
        edited(f"def total(items):\n{line}\n", "    return 0", line)


async def test_edit_file_answers_that_the_change_is_there(project):  # noqa: F811
    line = "    return sum(item.price for item in items)"
    (project / "cart.py").write_text(f"def total(items):\n{line}\n", encoding="utf-8")
    agent, gateway, _events = make(
        project,
        call("edit_file", path="cart.py", old_text="return 0", new_text=line),
        "Done.",
    )
    report = await agent.run("fix it", model=MODEL)
    assert report.changed == []
    assert "Nothing was changed: the new text is already at lines 2-2." in gateway.results()[0]


async def test_several_edits_of_one_file_go_together(project):  # noqa: F811
    edits = [
        {"old_text": "return 0", "new_text": "return sum(items)"},
        {"old_text": "def total", "new_text": "def cart_total"},
    ]
    agent, gateway, _events = make(
        project, call("edit_file", path="cart.py", edits=edits), "Done.", answers=[YES]
    )
    report = await agent.run("fix it", model=MODEL)
    assert report.changed == ["cart.py"]
    text = (project / "cart.py").read_text(encoding="utf-8")
    assert text == "def cart_total(items):\n    return sum(items)\n"


async def test_a_failed_edit_changes_nothing_and_says_which(project):  # noqa: F811
    edits = [
        {"old_text": "return 0", "new_text": "return 1"},
        {"old_text": "no such text", "new_text": "x"},
    ]
    agent, gateway, _events = make(
        project, call("edit_file", path="cart.py", edits=edits), "Done.", answers=[YES]
    )
    report = await agent.run("fix it", model=MODEL)
    assert report.changed == []
    assert (project / "cart.py").read_text(encoding="utf-8") == TOTAL
    failed = gateway.results()[0]
    assert "nothing was changed" in failed and "edit 2: old_text was not found" in failed
    assert "edit 1:" not in failed


def test_overlapping_edits_are_refused():
    edits = [
        ("def total(items):\n    return 0", "def t", False, None),
        ("return 0", "return 1", False, None),
    ]
    try:
        edited_all(TOTAL, edits)
        raise AssertionError("overlapping edits should be refused")
    except ToolError as exc:
        assert "edit 2 overlaps edit 1" in str(exc)


def test_edits_already_made_are_listed_and_the_rest_applied():
    line = "    return sum(item.price for item in items)"
    after, already = edited_all(
        f"def total(items):\n{line}\n",
        [("return 0", line, False, None), ("def total", "def cart_total", False, None)],
    )
    assert after == f"def cart_total(items):\n{line}\n"
    assert already == [
        "edit 1: Nothing was changed: the new text is already at lines 2-2. If you meant another place, copy its old text exactly."
    ]


def test_the_edit_schema_stays_small_and_takes_edits(project):  # noqa: F811
    agent, _gateway, _events = make(project)
    spec = next(item for item in agent.toolbox.specs if item["name"] == "edit_file")
    assert spec["parameters"]["required"] == ["path", "line"]
    assert set(spec["parameters"]["properties"]) == {
        "path",
        "old_text",
        "new_text",
        "line",
        "edits",
    }


def test_a_short_new_text_that_is_in_the_file_proves_nothing():
    # "return x" stands once in this file, so a mistyped old_text must not be "done".
    with pytest.raises(ToolError, match="not found"):
        edited("def f(a):\n    return x\n", "return y", "return x")


def test_a_mistyped_old_text_whose_new_text_is_in_the_file_is_already_there():
    line = "    return sum(item.price for item in items)"
    with pytest.raises(AlreadyThere, match="already at lines 2-2"):
        edited(
            f"def total(items):\n{line}\n", "    return sum(item.prices for item in items)", line
        )


async def test_several_edits_count_as_reading_and_as_one_approval_diff(project):  # noqa: F811
    # The same rules as one edit: the file is read first, and the approval shows one change.
    (project / "cart.py").write_text(TOTAL, encoding="utf-8")
    several = call(
        "edit_file",
        path="cart.py",
        edits=[
            {"old_text": "def total(items):", "new_text": "def cart_total(items):"},
            {"old_text": "return 0", "new_text": "return sum(items)"},
        ],
    )
    agent, gateway, events = make(
        project,
        call("read_file", path="cart.py"),
        several,
        call("write_file", path="cart.py", content=TOTAL),
        "Done.",
        answers=[YES, YES],
    )
    await agent.run("Fix the total", model=MODEL)
    assert events.asked[0].change.content == "def cart_total(items):\n    return sum(items)\n"
    assert "read it first" not in gateway.results()[2]


def test_a_done_edit_sent_again_is_already_there_though_the_new_text_is_like_the_old():
    old = 'return parse(text).get("database_url")'
    new = 'return parse(text).get("database_url", None)'
    with pytest.raises(AlreadyThere, match="already at lines 2-2"):
        edited(f"def database(text):\n    {new}\n", old, new)
    old, new = "if len(self.entries) > self.limit:", "if len(self.entries) >= self.limit:"
    with pytest.raises(AlreadyThere):  # Another line with some of the same words is no match.
        edited(f"if self.entries and self.entries[-1] == entry:\n    return\n{new}\n", old, new)


def test_another_place_that_is_closer_to_the_old_text_is_named():
    old = 'return parse(text).get("database_url")'
    new = 'return parse(text).get("database_url", None)'
    # Another place that is close to the old text is still named.
    other = (
        f'def database(text):\n    {new}\n\ndef two(t):\n    return parse(t).get("database_url")\n'
    )
    with pytest.raises(ToolError, match="closest part"):
        edited(other, old, new)


async def test_a_test_run_without_tests_names_the_projects_own_command(project):  # noqa: F811
    (project / "test_cart.py").write_text("def test_one():\n    assert True\n", encoding="utf-8")
    agent, gateway, _events = make(
        project, call("run_command", command="echo 'Ran 0 tests in 0.0s'"), "Done.", answers=[YES]
    )
    await agent.run("run the tests", model=MODEL)
    assert "This project's tests run with:" in gateway.results()[0]
    assert "pytest" in gateway.results()[0]
