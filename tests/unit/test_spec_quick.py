# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
# ruff: noqa: F811  (the console fixture is shared with test_console)
"""/spec quick and /spec from: one model reply becomes the three files, after one yes."""

import pytest

from anka.agent import quick_spec
from tests.scripted import ScriptedGateway
from tests.unit.test_console import console_shell  # noqa: F401  (the console fixture)

REPLY = (
    "## FILE: requirements.md\n1. The notes are saved.\n"
    "## FILE: design.md\nOne JSON file per note.\n"
    "## FILE: tasks.md\n- [ ] 1. Write the store.\n"
)


def answer(shell, value):
    async def choose(_title, _options, _selected=None):
        return value

    shell.screen.choose_async = choose


def test_one_reply_is_shown_then_written_after_one_yes(console_shell, tmp_path):
    console_shell.gateway = ScriptedGateway(REPLY)
    answer(console_shell, "yes")
    out = console_shell.run("/spec quick notes Notes that are saved to disk")
    folder = console_shell.root_path / "specs" / "notes"
    assert "Write these three files" not in out  # The question is in the box, not in the text.
    assert (folder / "requirements.md").read_text(encoding="utf-8").startswith("1. The notes")
    assert (folder / "tasks.md").is_file() and "/spec run notes" in out


def test_no_writes_nothing(console_shell):
    console_shell.gateway = ScriptedGateway(REPLY)
    answer(console_shell, None)
    out = console_shell.run("/spec quick notes Notes")
    assert "Nothing was written" in out
    assert not (console_shell.root_path / "specs" / "notes").exists()


def test_a_reply_without_the_three_parts_is_refused_and_nothing_is_written(console_shell):
    console_shell.gateway = ScriptedGateway("Here is some prose, no files.")
    answer(console_shell, "yes")
    with pytest.raises(RuntimeError, match="did not hold the three files"):
        console_shell.run("/spec quick notes Notes")
    assert not (console_shell.root_path / "specs" / "notes").exists()


def test_a_spec_that_exists_is_not_asked_for_again(console_shell):
    folder = console_shell.root_path / "specs" / "notes"
    folder.mkdir(parents=True)
    for name in quick_spec.PARTS:
        (folder / name).write_text("mine\n", encoding="utf-8")
    gateway = ScriptedGateway()
    console_shell.gateway = gateway
    with pytest.raises(RuntimeError, match="has its three files"):
        console_shell.run("/spec quick notes Notes")
    assert gateway.requests == []  # No model call for a spec that is there.


def test_a_sentence_names_the_spec_and_asks_for_one_yes(console_shell):
    console_shell.gateway = ScriptedGateway(REPLY)
    answer(console_shell, "yes")
    console_shell.run("/spec from write the whole spec for a notes app")
    assert (console_shell.root_path / "specs" / "notes-app" / "design.md").is_file()


def test_a_design_text_file_is_sent_as_data(console_shell):
    (console_shell.root_path / "docs").mkdir()
    (console_shell.root_path / "docs" / "flow.md").write_text("Save, then list.", encoding="utf-8")
    gateway = ScriptedGateway(REPLY)
    console_shell.gateway = gateway
    answer(console_shell, "yes")
    console_shell.run("/spec quick notes --design docs/flow.md keep it small")
    assert "Save, then list." in gateway.requests[0].prompt
    assert "Design (data):" in gateway.requests[0].prompt


def test_a_design_outside_the_project_or_a_picture_is_refused(console_shell, tmp_path):
    gateway = ScriptedGateway(REPLY)
    console_shell.gateway = gateway
    (console_shell.root_path / "flow.png").write_bytes(b"\x89PNG")
    with pytest.raises(RuntimeError):
        console_shell.run("/spec quick notes --design ../../etc/passwd idea")
    with pytest.raises(RuntimeError):
        console_shell.run("/spec quick notes --design flow.png idea")
    assert gateway.requests == []


def test_a_name_comes_from_the_first_plain_words_of_the_sentence():
    assert quick_spec.quick_name("write the whole spec for a notes app") == "notes-app"
    assert quick_spec.quick_name("Make a spec for my timer, with alarms") == "timer-with-alarms"
    assert quick_spec.quick_name("!!!") == ""


def test_an_empty_name_is_a_usage_message(console_shell):
    with pytest.raises(RuntimeError, match="Usage"):
        console_shell.run("/spec from ")
