# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The record of calls and answers: kept outside the project, short, masked, and whole-line safe.

Who could abuse it: a page or a file of the project (it can only change what it writes into the
project, never the record), a tool server (its answers are shown cut short and masked), an
unattended run (it writes the same lines), two consoles at once (appends never lose each other),
and an interruption in the middle of a line (the reader skips the half of it).
"""

import json

import pytest

from anka.agent import record as record_module
from anka.agent.events import AgentEvents, Approval, Decision
from anka.agent.record import Record
from anka.agent.tools import Toolbox, TurnContext
from anka.execution.checkpoint import CheckpointStore

SECRET = "sk-ant-api03-TESTVALUE1234567890"


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.delenv("ANKA_TEST_SECRET_TOKEN", raising=False)
    monkeypatch.setattr(record_module, "_secrets", lambda: [])
    return tmp_path / "config"


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "shop"
    root.mkdir()
    (root / "cart.py").write_text("x = 1\n", encoding="utf-8")
    return root


def test_the_record_lives_in_the_user_folder_and_not_in_the_project(config, project):
    record = Record(project)
    assert config in record.path.parents
    assert project not in record.path.parents


def test_entries_come_back_oldest_first_with_their_answer(config, project):
    record = Record(project)
    record.add("tool", "read_file cart.py", "done", "tool")
    record.add("approval:command", "Run this command?", "refused", "you")
    items = record.recent()
    assert [(item["kind"], item["answer"], item["by"]) for item in items] == [
        ("tool", "done", "tool"),
        ("approval:command", "refused", "you"),
    ]
    assert record.recent(1)[0]["kind"] == "approval:command"


def test_a_key_in_the_text_is_masked_before_it_is_written(config, project):
    record = Record(project)
    record.add("tool", f"run_command export ANTHROPIC_API_KEY={SECRET}", "done", "tool")
    raw = record.path.read_text(encoding="utf-8")
    assert SECRET not in raw and "[redacted]" in raw


def test_a_known_key_value_is_masked_even_without_a_name(config, project, monkeypatch):
    monkeypatch.setattr(record_module, "_secrets", lambda: ["plainvalue12345"])
    record = Record(project)
    record.add("tool", "fetch plainvalue12345 now", "done", "tool")
    assert "plainvalue12345" not in record.path.read_text(encoding="utf-8")


def test_long_text_is_cut_and_control_characters_are_removed(config, project):
    record = Record(project)
    record.add("tool", "a\x1b[31m" + "b" * 1000, "done", "tool")
    item = record.recent()[0]
    assert len(item["text"]) == record_module.TEXT_MAX
    assert "\x1b" not in item["text"]


def test_a_half_written_line_is_skipped_and_the_others_stay(config, project):
    record = Record(project)
    record.add("tool", "first", "done", "tool")
    with open(record.path, "a", encoding="utf-8") as handle:
        handle.write('{"time": "2026-01-01T00:00:00Z", "kind": "to')  # Cut off by a crash.
    record.add("tool", "second", "done", "tool")
    texts = [item["text"] for item in record.recent()]
    assert texts == ["first", "second"]


def test_the_file_moves_to_an_older_part_when_it_is_full(config, project, monkeypatch):
    monkeypatch.setattr(record_module, "MAX_BYTES", 300)
    record = Record(project)
    for number in range(8):
        record.add("tool", f"call {number}", "done", "tool")
    older = record.path.with_name(record.path.stem + ".1" + record_module.SUFFIX)
    assert older.exists()
    texts = [item["text"] for item in record.recent(100)]
    assert texts[-1] == "call 7" and "call 0" in texts  # Both parts are read, nothing is lost.


def test_a_record_that_cannot_be_written_does_not_stop_the_work(config, project):
    record = Record(project)
    record.path.parent.mkdir(parents=True)
    record.path.mkdir()  # A folder where the file should be.
    record.add("tool", "still runs", "done", "tool")  # No exception.
    assert record.recent() == []


def test_shown_says_when_nothing_is_recorded(config, project):
    assert Record(project).shown() == ["Nothing is recorded for this project yet."]


def test_shown_puts_time_answer_and_kind_in_one_line(config, project):
    record = Record(project)
    record.add("tool", "read_file cart.py", "done", "tool")
    line = record.shown()[0]
    assert "done" in line and "tool: read_file cart.py" in line


def test_another_project_has_its_own_record(config, project, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    Record(project).add("tool", "only here", "done", "tool")
    assert Record(other).recent() == []


class Quiet(AgentEvents):
    def __init__(self, answer):
        self.answer = answer

    async def approve(self, request):
        return self.answer


async def test_a_call_is_recorded_with_its_name_and_path_only(config, project):
    box = Toolbox(project, AgentEvents())
    turn = TurnContext("auto", CheckpointStore(project, project.parent / "state").begin("t"))
    call = {
        "name": "write_file",
        "arguments": {"path": "cart.py", "content": f"key = '{SECRET}'\n"},
    }
    await box.call(call, turn)
    raw = Record(project).path.read_text(encoding="utf-8")
    assert "write_file cart.py" in raw and SECRET not in raw


async def test_a_failed_call_is_recorded_as_failed(config, project):
    box = Toolbox(project, AgentEvents())
    turn = TurnContext("auto", CheckpointStore(project, project.parent / "state").begin("t"))
    await box.call({"name": "read_file", "arguments": {"path": "missing.py"}}, turn)
    assert Record(project).recent()[-1]["answer"] == "failed"


async def test_an_answer_to_an_approval_is_recorded_with_who_gave_it(config, project):
    box = Toolbox(project, Quiet(Decision(False, reason="no")))
    request = Approval("command", "Run this command?", "pytest -q")
    decision = await box._approve(request)
    assert decision.allowed is False
    item = Record(project).recent()[-1]
    assert (item["kind"], item["text"], item["answer"], item["by"]) == (
        "approval:command",
        "Run this command?",
        "refused",
        "you",
    )


async def test_an_always_answer_is_recorded_as_always(config, project):
    box = Toolbox(project, Quiet(Decision(True, always=True)))
    await box._approve(Approval("command", "Run this command?", "pytest -q"))
    assert Record(project).recent()[-1]["answer"] == "always"


def test_each_line_is_a_json_object(config, project):
    record = Record(project)
    record.add("tool", "x", "done", "tool")
    line = record.path.read_text(encoding="utf-8").splitlines()[0]
    assert json.loads(line)["kind"] == "tool"
