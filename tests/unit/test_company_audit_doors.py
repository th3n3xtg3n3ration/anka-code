# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The audit log written from a tool call, with the setting read from the user's own file.

Who could abuse it: a project that asks for no log (its file cannot switch it off), a command
whose text carries a key (it is hidden in the log), and a log written when nobody asked for it.
"""

import json

import pytest

from anka.agent import trust
from anka.agent.events import AgentEvents
from anka.agent.tools import Toolbox, ToolOutcome
from anka.company import audit, rules

KEY = "sk-" + "a1B2c3D4e5F6g7H8i9J0k1L2"


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder = tmp_path / "anka-home"
    folder.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(folder))
    monkeypatch.setattr(rules, "machine_folder", lambda *args, **kwargs: tmp_path / "no-admin")
    monkeypatch.setattr(trust, "allowed", lambda path: True)
    return folder


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "shop"
    root.mkdir()
    (root / ".anka.yaml").write_text("audit: false\n", encoding="utf-8")
    return root


def test_a_tool_call_is_written_when_the_user_turns_the_log_on(home, project):
    (home / "anka.yaml").write_text("audit: true\n", encoding="utf-8")
    box = Toolbox(project, AgentEvents())
    box._record_call(
        {"name": "run_command", "arguments": {"command": f"echo {KEY}"}}, ToolOutcome("ok")
    )
    lines = (audit.folder(home) / "log.jsonl").read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[-1])
    assert record["kind"] == "tool"
    assert record["fields"]["name"] == "run_command"
    assert record["fields"]["answer"] == "done"
    assert KEY not in lines[-1]
    assert audit.check(home).ok


def test_the_project_file_cannot_switch_the_log_off(home, project):
    (home / "anka.yaml").write_text("audit: true\n", encoding="utf-8")
    box = Toolbox(project, AgentEvents())
    box._record_call({"name": "read_file", "arguments": {"path": "a.py"}}, ToolOutcome("ok"))
    assert (audit.folder(home) / "log.jsonl").is_file()


def test_no_log_is_written_when_nobody_asked(home, project):
    box = Toolbox(project, AgentEvents())
    box._record_call({"name": "read_file", "arguments": {"path": "a.py"}}, ToolOutcome("ok"))
    assert not (audit.folder(home) / "log.jsonl").exists()
