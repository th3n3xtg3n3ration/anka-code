# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Moving a helper: export to one file, import after a look at it, refusals and no half files."""

import json
import os
import sys

import pytest
from typer.testing import CliRunner

from anka.agent import trust
from anka.agent.helpers import HelperStore
from anka.cli.main import app
from anka.workspace import config_root

AGENT = (
    "---\nname: reviewer\ndescription: Reads the project and reports what it finds\n---\n"
    "You read the code and say what is wrong. You change nothing.\n"
)


@pytest.fixture(autouse=True)
def trusted(monkeypatch):
    monkeypatch.setattr(trust, "allowed", lambda _root: True)


def project(base, name):
    folder = base / name
    (folder / ".anka" / "agents").mkdir(parents=True)
    (folder / ".anka" / "agents" / "reviewer.md").write_text(AGENT, encoding="utf-8")
    return folder


def invoke(root, *args):
    return CliRunner().invoke(app, ["helper", *args, "--root", str(root)], env={"COLUMNS": "300"})


def own_agents():
    folder = config_root() / "agents"
    return sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []


@pytest.fixture
def source(tmp_path):
    root = project(tmp_path, "source")
    store = HelperStore(root, "reviewer")
    store.set_goal("Keep calc.py correct")
    store.add_note("calc.py has no tests")
    store.add_task("Check the add function")
    done = store.add_task("Already checked")
    store.set_state(done["id"], "done", "Fine")
    return root


def export(root, path):
    return invoke(root, "export", "reviewer", str(path))


def test_export_then_import_into_another_project_keeps_the_parts(source, tmp_path):
    moved = tmp_path / "reviewer.json"
    assert export(source, moved).exit_code == 0
    document = json.loads(moved.read_text(encoding="utf-8"))
    assert document["format"] == "anka-helper" and document["version"] == 1
    assert document["notes"] == ["calc.py has no tests"]
    assert document["tasks"] == ["Check the add function"]  # Only the open task moves.
    assert document["goal"] == "Keep calc.py correct"

    other = project(tmp_path, "other")
    result = invoke(other, "import", str(moved), "--yes")
    assert result.exit_code == 0, result.output
    assert "Taken in as reviewer" in result.output
    assert (config_root() / "agents" / "reviewer.md").read_text(encoding="utf-8") == AGENT
    kept = HelperStore(other, "reviewer")
    assert kept.notes() == ["calc.py has no tests"]
    assert kept.goal() == {"text": "Keep calc.py correct"}
    assert [(task["text"], task["state"]) for task in kept.tasks()] == [
        ("Check the add function", "open")
    ]
    assert "Reads the project and reports" in invoke(other, "show", "reviewer").output


def test_the_import_shows_the_agent_file_and_its_counts_before_a_yes(source, tmp_path):
    moved = tmp_path / "reviewer.json"
    export(source, moved)
    other = project(tmp_path, "other")
    result = invoke(other, "import", str(moved))  # No terminal: nothing is taken in.
    assert result.exit_code == 1
    assert "You read the code and say what is wrong" in result.output
    assert "It keeps notes: 1, and open tasks: 1" in result.output
    assert "Nothing runs without a yes" in result.output
    assert own_agents() == [] and HelperStore(other, "reviewer").notes() == []


def test_a_name_already_taken_gets_a_number_and_its_own_notes(source, tmp_path):
    moved = tmp_path / "reviewer.json"
    export(source, moved)
    (config_root() / "agents").mkdir(parents=True)
    (config_root() / "agents" / "reviewer.md").write_text(AGENT, encoding="utf-8")
    other = project(tmp_path, "other")
    result = invoke(other, "import", str(moved), "--yes")
    assert result.exit_code == 0, result.output
    assert own_agents() == ["reviewer-2.md", "reviewer.md"]
    assert "name: reviewer-2\n" in (config_root() / "agents" / "reviewer-2.md").read_text(
        encoding="utf-8"
    )
    assert HelperStore(other, "reviewer-2").notes() == ["calc.py has no tests"]
    assert HelperStore(other, "reviewer").notes() == []


def test_export_never_replaces_a_file_and_refuses_an_unknown_helper(source, tmp_path):
    target = tmp_path / "taken.json"
    target.write_text("mine", encoding="utf-8")
    result = export(source, target)
    assert result.exit_code == 1 and target.read_text(encoding="utf-8") == "mine"
    unknown = invoke(source, "export", "nobody", str(tmp_path / "new.json"))
    assert unknown.exit_code == 1 and not (tmp_path / "new.json").exists()


def test_export_refuses_a_helper_file_with_a_key_in_it(source, tmp_path):
    path = source / ".anka" / "agents" / "reviewer.md"
    path.write_text(AGENT + "api_key = abcdef1234567890\n", encoding="utf-8")
    result = export(source, tmp_path / "out.json")
    assert result.exit_code == 1
    assert "looks like a password or a key" in result.output
    assert not (tmp_path / "out.json").exists()


def test_a_file_with_a_key_in_a_note_is_refused_and_nothing_is_kept(source, tmp_path):
    moved = tmp_path / "reviewer.json"
    export(source, moved)
    document = json.loads(moved.read_text(encoding="utf-8"))
    document["notes"] = ["password: hunter2hunter2"]
    moved.write_text(json.dumps(document), encoding="utf-8")
    other = project(tmp_path, "other")
    result = invoke(other, "import", str(moved), "--yes")
    assert result.exit_code == 1
    assert "looks like a password or a key" in result.output
    assert own_agents() == [] and HelperStore(other, "reviewer").notes() == []


BROKEN = {
    "not json": "this is not json",
    "another format": json.dumps({"format": "other", "version": 1}),
    "another version": json.dumps({"format": "anka-helper", "version": 2, "agent": AGENT}),
    "no agent": json.dumps({"format": "anka-helper", "version": 1, "agent": ""}),
    "agent without description": json.dumps(
        {"format": "anka-helper", "version": 1, "agent": "---\nname: x\n---\nText\n"}
    ),
    "notes not a list": json.dumps(
        {"format": "anka-helper", "version": 1, "agent": AGENT, "notes": "one"}
    ),
    "too many notes": json.dumps(
        {
            "format": "anka-helper",
            "version": 1,
            "agent": AGENT,
            "notes": [f"n{i}" for i in range(41)],
        }
    ),
    "goal too long": json.dumps(
        {"format": "anka-helper", "version": 1, "agent": AGENT, "goal": "g" * 400}
    ),
    "a number as a task": json.dumps(
        {"format": "anka-helper", "version": 1, "agent": AGENT, "tasks": [3]}
    ),
    "a key as a task": json.dumps(
        {
            "format": "anka-helper",
            "version": 1,
            "agent": AGENT,
            "tasks": ["token = abcdef1234567890"],
        }
    ),
}


@pytest.mark.parametrize("text", list(BROKEN.values()), ids=list(BROKEN))
def test_a_broken_file_is_refused_and_nothing_is_kept(tmp_path, text):
    moved = tmp_path / "broken.json"
    moved.write_text(text, encoding="utf-8")
    other = project(tmp_path, "other")
    result = invoke(other, "import", str(moved), "--yes")
    assert result.exit_code == 1, result.output
    assert own_agents() == []
    assert HelperStore(other, "reviewer").notes() == []
    assert HelperStore(other, "reviewer").tasks() == []


def test_a_file_too_big_is_refused_before_it_is_read(tmp_path):
    moved = tmp_path / "big.json"
    moved.write_text("x" * 1_000_001, encoding="utf-8")
    result = invoke(project(tmp_path, "other"), "import", str(moved), "--yes")
    assert result.exit_code == 1 and "larger than" in result.output


@pytest.mark.skipif(sys.platform == "win32", reason="creating links needs rights on Windows")
def test_a_link_is_not_read_as_a_moved_helper(source, tmp_path):
    moved = tmp_path / "reviewer.json"
    export(source, moved)
    link = tmp_path / "link.json"
    os.symlink(moved, link)
    result = invoke(project(tmp_path, "other"), "import", str(link), "--yes")
    assert result.exit_code == 1 and "plain file" in result.output
    assert own_agents() == []


def test_an_interruption_while_the_notes_are_written_leaves_no_half_helper(
    source, tmp_path, monkeypatch
):
    moved = tmp_path / "reviewer.json"
    export(source, moved)

    def broken(self, notes, tasks, goal):
        raise OSError("disk full")

    monkeypatch.setattr(HelperStore, "restore", broken)
    other = project(tmp_path, "other")
    result = invoke(other, "import", str(moved), "--yes")
    assert result.exit_code == 1
    assert own_agents() == []  # The agent file was taken back, and its temporary copy too.
    assert HelperStore(other, "reviewer").notes() == []


def test_a_helper_with_notes_already_here_is_not_merged_into(source, tmp_path):
    moved = tmp_path / "reviewer.json"
    export(source, moved)
    other = project(tmp_path, "other")
    HelperStore(other, "reviewer-2").add_note("old note")
    (config_root() / "agents").mkdir(parents=True)
    (config_root() / "agents" / "reviewer.md").write_text(AGENT, encoding="utf-8")
    store = HelperStore(other, "reviewer-2")
    # The name the import will pick already has notes in this project, so nothing is merged.
    result = invoke(other, "import", str(moved), "--yes")
    assert result.exit_code == 1 and "already keeps notes" in result.output
    assert store.notes() == ["old note"] and own_agents() == ["reviewer.md"]
