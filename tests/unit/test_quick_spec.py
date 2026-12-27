# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A quick spec writes three files from one reply, all or nothing."""

from pathlib import Path

import pytest

from anka.agent import quick_spec
from anka.agent.quick_spec import PARTS, design_source, split_reply, write_quick

REPLY = """Here is the spec.
## FILE: requirements.md
Requirement 1: the notes are saved.
## FILE: design.md
Store them in one file.
## FILE: tasks.md
- [ ] 1. Write the store.
"""


def texts():
    return {"requirements.md": "R\n", "design.md": "D\n", "tasks.md": "T\n"}


def test_one_reply_gives_three_files():
    found = split_reply(REPLY)
    assert set(found) == set(PARTS)
    assert found["design.md"] == "Store them in one file.\n"


@pytest.mark.parametrize(
    "reply",
    [
        "",
        "## FILE: requirements.md\nR\n## FILE: design.md\nD\n",  # tasks missing
        "## FILE: requirements.md\n## FILE: design.md\nD\n## FILE: tasks.md\nT",  # empty part
        "## FILE: ../evil.md\nX\n## FILE: design.md\nD\n## FILE: tasks.md\nT\n",
        "## FILE: requirements.md\nR\n## FILE: requirements.md\nR2\n## FILE: design.md\nD\n## FILE: tasks.md\nT",
    ],
)
def test_a_reply_without_all_three_parts_writes_nothing(reply):
    assert split_reply(reply) is None


def test_the_three_files_are_written_into_a_new_spec_folder(tmp_path):
    folder = tmp_path / "specs" / "notes"
    written = write_quick(folder, texts(), tmp_path)
    assert written == [
        "specs/notes/requirements.md",
        "specs/notes/design.md",
        "specs/notes/tasks.md",
    ]
    assert (folder / "design.md").read_text(encoding="utf-8") == "D\n"


def test_a_spec_that_already_has_a_file_is_never_overwritten(tmp_path):
    folder = tmp_path / "specs" / "notes"
    folder.mkdir(parents=True)
    (folder / "design.md").write_text("mine", encoding="utf-8")
    with pytest.raises(FileExistsError):
        write_quick(folder, texts(), tmp_path)
    assert (folder / "design.md").read_text(encoding="utf-8") == "mine"
    assert not (folder / "requirements.md").exists()


def test_a_folder_outside_the_project_is_refused(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    with pytest.raises(ValueError):
        write_quick(tmp_path / "elsewhere", texts(), project)
    assert not (tmp_path / "elsewhere").exists()  # Nothing is written before the refusal.
    with pytest.raises(ValueError):
        write_quick(project / ".." / "escape", texts(), project)


def test_a_failure_in_the_middle_leaves_no_partial_spec(tmp_path, monkeypatch):
    folder = tmp_path / "specs" / "notes"
    calls = []

    def failing(target, data):
        calls.append(target.name)
        if target.name == "design.md":
            raise OSError("disk full")
        Path(target).write_bytes(data)

    monkeypatch.setattr(quick_spec, "atomic_write", failing)
    with pytest.raises(OSError):
        write_quick(folder, texts(), tmp_path)
    assert calls == ["requirements.md", "design.md"]
    assert not any((folder / name).exists() for name in PARTS)


def test_a_picture_design_needs_a_model_that_sees_pictures():
    assert design_source("design.md", can_see_pictures=False) == "text"
    assert design_source("flow.PNG", can_see_pictures=True) == "picture"
    with pytest.raises(ValueError):
        design_source("flow.png", can_see_pictures=False)
    with pytest.raises(ValueError):
        design_source("tool.exe", can_see_pictures=True)
