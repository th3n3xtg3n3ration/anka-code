"""edit_file: a change that is in the file already is not a failure; several edits go together."""

import pytest

from anka.agent.edits import AlreadyThere, edited, edited_all
from anka.conversation.tools import ToolError
from tests.scripted import MODEL, call
from tests.unit.test_agent import YES, make, project  # noqa: F401  (the fixture)

TOTAL = "def total(items):\n    return 0\n"


def test_a_change_already_in_the_file_is_reported_not_failed():
    with_it = "def total(items):\n    return sum(items)\n"
    with pytest.raises(AlreadyThere, match="lines 2-2"):
        edited(with_it, "return 0", "return sum(items)")


async def test_edit_file_answers_that_the_change_is_there(project):  # noqa: F811
    (project / "cart.py").write_text("def total(items):\n    return sum(items)\n", encoding="utf-8")
    agent, gateway, _events = make(
        project,
        call("edit_file", path="cart.py", old_text="return 0", new_text="return sum(items)"),
        "Done.",
    )
    report = await agent.run("fix it", model=MODEL)
    assert report.changed == []
    assert "This change is already in the file, lines 2-2." in gateway.results()[0]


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
        ("def total(items):\n    return 0", "def t", False),
        ("return 0", "return 1", False),
    ]
    try:
        edited_all(TOTAL, edits)
        raise AssertionError("overlapping edits should be refused")
    except ToolError as exc:
        assert "edit 2 overlaps edit 1" in str(exc)


def test_edits_already_made_are_listed_and_the_rest_applied():
    after, already = edited_all(
        "def total(items):\n    return sum(items)\n",
        [("return 0", "return sum(items)", False), ("def total", "def cart_total", False)],
    )
    assert after == "def cart_total(items):\n    return sum(items)\n"
    assert already == ["edit 1: This change is already in the file, lines 2-2."]


def test_the_edit_schema_stays_small_and_takes_edits(project):  # noqa: F811
    agent, _gateway, _events = make(project)
    spec = next(item for item in agent.toolbox.specs if item["name"] == "edit_file")
    assert spec["parameters"]["required"] == ["path"]
    assert set(spec["parameters"]["properties"]) == {
        "path",
        "old_text",
        "new_text",
        "replace_all",
        "edits",
    }
