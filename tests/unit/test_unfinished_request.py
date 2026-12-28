# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A request that did not finish, because its process was killed: kill -9 of a real child process."""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from anka.agent import Agent
from anka.agent.engine import INTERRUPTED
from anka.desktop.api import Api
from anka.protocols.messages import MessageRole
from tests.scripted import MODEL, ScriptedGateway
from tests.unit.test_agent import YES, Recorder


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    (root / "tests").mkdir(parents=True)
    (root / "cart.py").write_text("def total(items):\n    return 0\n", encoding="utf-8")
    (root / "tests" / "test_cart.py").write_text(
        "from cart import total\n\n\ndef test_total():\n    assert total([2, 3]) == 5\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


CHILD = Path(__file__).with_name("unfinished_child.py")
REQUEST = "fix the total"
REPO = Path(__file__).resolve().parents[2]


def killed_run(project, tmp_path, where):
    """Run the child until it reaches the point, then kill it with SIGKILL (TerminateProcess on Windows)."""
    marker = tmp_path / f"marker-{where}.txt"
    env = dict(os.environ, PYTHONPATH=str(REPO))
    proc = subprocess.Popen(
        [sys.executable, str(CHILD), str(project), where, str(marker)], cwd=REPO, env=env
    )
    try:
        deadline = time.monotonic() + 90
        while not marker.exists() or not marker.read_text(encoding="utf-8").strip():
            assert proc.poll() is None, "the child ended before the point"
            assert time.monotonic() < deadline, "the child did not reach the point"
            time.sleep(0.05)
    finally:
        proc.kill()
        proc.wait()
    return marker.read_text(encoding="utf-8").split("\n")[1]


def restarted(project, *replies):
    gateway = ScriptedGateway(*replies)
    agent = Agent(gateway, project, Recorder(answers=[YES]))
    return agent, gateway


WHERE = ["before", "tool", "edit"]


@pytest.mark.parametrize("where", WHERE)
async def test_the_restarted_console_asks_about_the_request(project, tmp_path, where):
    session_id = killed_run(project, tmp_path, where)
    agent, _gateway = restarted(project)
    agent.resume(session_id)
    pending = agent.unfinished_request()
    assert pending is not None
    assert pending["request"] == REQUEST
    assert pending["files"] == (["cart.py"] if where == "edit" else [])


@pytest.mark.parametrize("where", WHERE)
async def test_go_on_continues_from_the_saved_messages(project, tmp_path, where):
    session_id = killed_run(project, tmp_path, where)
    agent, gateway = restarted(project, "Done.")
    agent.resume(session_id)
    report = await agent.go_on_unfinished(MODEL)
    assert report.status != "stopped"
    messages = gateway.requests[0].messages
    roles = [item.role for item in messages]
    expected = {
        "before": [MessageRole.USER],
        "tool": [MessageRole.USER, MessageRole.ASSISTANT, MessageRole.TOOL],
        "edit": [MessageRole.USER, MessageRole.ASSISTANT, MessageRole.TOOL],
    }[where]
    assert roles == expected
    assert REQUEST in messages[0].content
    if where == "tool":  # The call that was running is not known to have run.
        assert INTERRUPTED in messages[-1].content
    # Going on does not roll the edit back: the file keeps what was approved.
    expected_text = "return sum(items)" if where == "edit" else "return 0"
    assert expected_text in (project / "cart.py").read_text(encoding="utf-8")
    assert agent.unfinished_request() is None
    later, _gateway = restarted(project)
    later.resume(session_id)
    assert later.unfinished_request() is None


@pytest.mark.parametrize("where", WHERE)
async def test_take_back_restores_files_and_says_so(project, tmp_path, where):
    session_id = killed_run(project, tmp_path, where)
    agent, _gateway = restarted(project)
    agent.resume(session_id)
    restored, left = agent.take_back_unfinished()
    assert left == []
    assert restored == (["cart.py"] if where == "edit" else [])
    assert "return 0" in (project / "cart.py").read_text(encoding="utf-8")
    assert agent.unfinished_request() is None
    later, _gateway = restarted(project)
    later.resume(session_id)
    assert later.unfinished_request() is None


async def test_take_back_leaves_a_file_changed_since_alone(project, tmp_path):
    session_id = killed_run(project, tmp_path, "edit")
    (project / "cart.py").write_text("def total(items):\n    return 42\n", encoding="utf-8")
    agent, _gateway = restarted(project)
    agent.resume(session_id)
    restored, left = agent.take_back_unfinished()
    assert restored == []
    assert left == ["cart.py"]
    assert "return 42" in (project / "cart.py").read_text(encoding="utf-8")


@pytest.mark.parametrize("where", WHERE)
async def test_leave_keeps_the_files_as_they_are(project, tmp_path, where):
    session_id = killed_run(project, tmp_path, where)
    agent, _gateway = restarted(project)
    agent.resume(session_id)
    agent.leave_unfinished()
    assert agent.unfinished_request() is None
    text = (project / "cart.py").read_text(encoding="utf-8")
    assert ("return sum(items)" in text) == (where == "edit")
    later, _gateway = restarted(project)
    later.resume(session_id)
    assert later.unfinished_request() is None


async def test_a_conversation_open_in_a_living_process_is_not_offered(project, tmp_path):
    session_id = killed_run(project, tmp_path, "edit")
    agent, _gateway = restarted(project)
    # Another living process (this test's parent) has the conversation open.
    mark = agent.sessions.storage_dir / f"{session_id}.open"
    mark.write_text(str(os.getppid()), encoding="utf-8")
    agent.resume(session_id)
    assert agent.unfinished_request() is None


def test_the_window_offers_the_question_and_takes_back(project, tmp_path):
    session_id = killed_run(project, tmp_path, "edit")
    api = Api(folder=project)
    try:
        asked = api.call("unfinished", {"root": str(project), "session": session_id})
        assert asked["ok"] and asked["request"] == REQUEST and asked["files"] == ["cart.py"]
        answer = api.call(
            "unfinished_answer", {"root": str(project), "session": session_id, "choice": "back"}
        )
        assert answer["ok"] and answer["restored"] == ["cart.py"] and answer["left"] == []
        assert "return 0" in (project / "cart.py").read_text(encoding="utf-8")
        again = api.call("unfinished", {"root": str(project), "session": session_id})
        assert again["ok"] and again["request"] == ""
    finally:
        api._shutdown()


def test_the_window_leaves_a_changed_file_alone(project, tmp_path):
    session_id = killed_run(project, tmp_path, "edit")
    (project / "cart.py").write_text("someone else\n", encoding="utf-8")
    api = Api(folder=project)
    try:
        answer = api.call(
            "unfinished_answer", {"root": str(project), "session": session_id, "choice": "back"}
        )
        assert answer["ok"] and answer["restored"] == [] and answer["left"] == ["cart.py"]
        assert (project / "cart.py").read_text(encoding="utf-8") == "someone else\n"
    finally:
        api._shutdown()


async def test_going_on_in_the_console_is_work_that_can_be_stopped_and_no_command():
    from types import SimpleNamespace

    from anka.cli.shell import AnkaInteractiveShell

    shell = AnkaInteractiveShell.__new__(AnkaInteractiveShell)
    pending = {
        "request": "stop everything",
        "files": [],
    }  # As a command this would do other things.
    shell.agent = SimpleNamespace(unfinished_request=lambda: pending)
    shell._unfinished_due, shell._work = True, None
    seen = []

    async def choose(question, options, default):
        return "go"

    async def run_agent(text):
        seen.append((text, shell._work is not None))

    shell.screen = SimpleNamespace(choose_async=choose)
    shell._run_agent = run_agent
    shell._handle_and_report = shell.handle
    await shell._ask_unfinished()
    assert seen == [("stop everything", True)]
    assert shell._work is None and not shell._going_on
