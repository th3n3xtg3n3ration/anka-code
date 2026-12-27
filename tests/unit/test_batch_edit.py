# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""read_batch with a closing edit_files: found files, one question for the whole change, and the rounds it saves."""

from anka.agent import tools as tools_module
from tests.scripted import MODEL, call
from tests.unit.test_agent import NO, YES, make, project  # noqa: F401  (the fixture)


def _rename_batch():
    return call(
        "read_batch",
        calls=[
            {"tool": "search", "arguments": {"pattern": "old_name"}},
            {
                "tool": "edit_files",
                "each": "$1.paths",
                "arguments": {
                    "files": {
                        "path": "$item",
                        "edits": [{"old_text": "old_name", "new_text": "new_name", "every": True}],
                    }
                },
            },
        ],
    )


async def test_a_search_then_one_closing_edit_changes_every_found_file(project):  # noqa: F811
    for name in ("a.py", "b.py"):
        (project / name).write_text("x = old_name\n", encoding="utf-8")
    (project / "c.py").write_text("untouched\n", encoding="utf-8")
    agent, gateway, events = make(project, _rename_batch(), "Done.", answers=[YES])
    report = await agent.run("rename old_name to new_name", model=MODEL)
    assert sorted(report.changed) == ["a.py", "b.py"]
    assert (project / "a.py").read_text(encoding="utf-8") == "x = new_name\n"
    assert (project / "c.py").read_text(encoding="utf-8") == "untouched\n"
    assert len(events.asked) == 1  # One question for the whole change.
    assert len(gateway.requests) == 2  # The batch, then the answer: no round per file.


async def test_a_declined_closing_edit_changes_nothing(project):  # noqa: F811
    (project / "a.py").write_text("x = old_name\n", encoding="utf-8")
    agent, _gateway, _events = make(project, _rename_batch(), "Done.", answers=[NO])
    report = await agent.run("rename it", model=MODEL)
    assert report.status == "declined" and not report.changed
    assert (project / "a.py").read_text(encoding="utf-8") == "x = old_name\n"


async def test_an_edit_that_is_not_the_last_call_is_refused(project):  # noqa: F811
    (project / "a.py").write_text("x = 1\n", encoding="utf-8")
    edit = {"tool": "edit_files", "arguments": {"files": [{"path": "a.py", "edits": []}]}}
    batch = call("read_batch", calls=[edit, {"tool": "list_files", "arguments": {}}])
    agent, gateway, _events = make(project, batch, "Done.")
    await agent.run("x", model=MODEL)
    assert "as its last call" in gateway.results()[0]


async def test_each_with_edit_needs_one_entry_with_item(project):  # noqa: F811
    batch = call(
        "read_batch",
        calls=[
            {"tool": "list_files", "arguments": {}},
            {"tool": "edit_files", "each": "$1.paths", "arguments": {"files": [{"path": "a.py"}]}},
        ],
    )
    agent, gateway, _events = make(project, batch, "Done.")
    await agent.run("x", model=MODEL)
    assert "one files entry" in gateway.results()[0]


async def test_an_edit_for_too_many_files_is_refused_and_nothing_changes(project):  # noqa: F811
    for number in range(tools_module.batch.MAX_EDIT_FILES + 1):
        (project / f"f{number}.py").write_text("x = old_name\n", encoding="utf-8")
    agent, gateway, events = make(project, _rename_batch(), "Done.")
    report = await agent.run("rename", model=MODEL)
    assert "at most 20" in gateway.results()[0] and not report.changed and not events.asked


async def test_the_rounds_a_rename_takes_with_and_without_the_batch(project):  # noqa: F811
    """Scripted case: three files to rename. Alone it takes a search, a read per file, the edit, the answer."""
    for name in ("a.py", "b.py", "c.py"):
        (project / name).write_text("x = old_name\n", encoding="utf-8")
    alone = [
        call("search", pattern="old_name"),
        call("read_file", path="a.py"),
        call("read_file", path="b.py"),
        call("read_file", path="c.py"),
        call(
            "edit_files",
            files=[
                {
                    "path": name,
                    "edits": [{"old_text": "old_name", "new_text": "new_name", "every": True}],
                }
                for name in ("a.py", "b.py", "c.py")
            ],
        ),
        "Done.",
    ]
    agent, gateway, _events = make(project, *alone, answers=[YES])
    await agent.run("rename old_name to new_name", model=MODEL)
    alone_rounds = len(gateway.requests)
    for name in ("a.py", "b.py", "c.py"):
        (project / name).write_text("x = old_name\n", encoding="utf-8")
    agent, gateway, _events = make(project, _rename_batch(), "Done.", answers=[YES])
    await agent.run("rename old_name to new_name", model=MODEL)
    batch_rounds = len(gateway.requests)
    print(f"\nrounds alone={alone_rounds} with the batch={batch_rounds}")
    assert batch_rounds < alone_rounds
