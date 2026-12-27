# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Another coding agent over ACP, with a stand-in agent that speaks the protocol."""

import asyncio
import os
import sys
import threading
import time
from pathlib import Path

import pytest

from anka.agent import acp_client
from anka.agent.acp_client import (
    AcpClient,
    AcpError,
    command_environment,
    named_request,
    parse_command,
    permitted,
    run_in_copy,
    run_task,
)
from anka.agent.specialists import Specialist, _load
from anka.execution.isolation import isolation_available
from anka.execution.process import pid_alive

STANDIN = Path(__file__).with_name("standin_acp_agent.py")
needs_sandbox = pytest.mark.skipif(not isolation_available(), reason="no sandbox here")


def argv(mode, *extra):
    return [sys.executable, str(STANDIN), mode, *extra]


def wait_for(path, seconds=20):
    """Wait until an agent has written a file; a bounded check, not a fixed sleep."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if path.is_file() and path.read_text(encoding="utf-8").strip():
            return path.read_text(encoding="utf-8").strip()
        time.sleep(0.02)
    raise AssertionError(f"{path} was not written")


def wait_gone(pid, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if not pid_alive(pid):
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "app.py").write_text("print('hi')\n", encoding="utf-8")
    return root


@pytest.fixture
def copy(tmp_path):
    folder = tmp_path / "copy"
    folder.mkdir()
    (folder / "app.py").write_text("print('hi')\n", encoding="utf-8")
    return folder


def run_places(copy, scratch, target, kind="edit", mode="places"):
    client = AcpClient(argv(mode, target, kind), copy, scratch, timeout=30)
    return client.run("task")


def test_normal_run_allows_edits_in_copy_and_refuses_commands(copy, tmp_path):
    status, answer = AcpClient(argv("normal"), copy, tmp_path / "s", timeout=30).run("make it")
    assert status == "done"
    assert "edit allowed, command refused" in answer
    assert (copy / "made.txt").read_text(encoding="utf-8") == "from the agent\n"


# The rule for each named place: it must resolve inside the copy, links followed.


def test_a_relative_place_inside_the_copy_is_allowed(copy, tmp_path):
    status, answer = run_places(copy, tmp_path / "s", "app.py")
    assert "request allowed" in answer
    assert (copy / "app.py").read_text(encoding="utf-8") == "from the agent\n"


def test_the_absolute_path_of_the_real_project_is_refused(copy, project, tmp_path):
    status, answer = run_places(copy, tmp_path / "s", str(project / "app.py"))
    assert "request refused" in answer
    assert (project / "app.py").read_text(encoding="utf-8") == "print('hi')\n"


def test_dot_dot_out_of_the_copy_is_refused(copy, tmp_path):
    outside = copy.parent / "escape.txt"
    status, answer = run_places(copy, tmp_path / "s", str(copy / ".." / "escape.txt"))
    assert "request refused" in answer
    assert not outside.exists()


def test_a_link_out_of_the_copy_is_refused(copy, project, tmp_path):
    (copy / "link").symlink_to(project, target_is_directory=True)
    status, answer = run_places(copy, tmp_path / "s", "link/app.py")
    assert "request refused" in answer
    assert (project / "app.py").read_text(encoding="utf-8") == "print('hi')\n"


def test_an_edit_that_names_no_place_is_refused(copy, tmp_path):
    status, answer = run_places(copy, tmp_path / "s", "NONE")
    assert "request refused" in answer


def test_a_read_outside_the_copy_is_refused(copy, project, tmp_path):
    status, answer = run_places(copy, tmp_path / "s", str(project / "app.py"), kind="read")
    assert "request refused" in answer


def test_the_rule_is_a_function_of_kind_and_places(copy):
    assert permitted(
        "edit",
        copy,
        {"toolCall": {"kind": "edit", "locations": [{"path": "a.py"}]}},
        acp_client.allow_kind,
    )
    assert not permitted("edit", copy, {"toolCall": {"kind": "edit"}}, acp_client.allow_kind)
    assert not permitted("execute", copy, {"toolCall": {"kind": "execute"}}, acp_client.allow_kind)
    assert permitted("think", copy, {"toolCall": {"kind": "think"}}, acp_client.allow_kind)


def test_the_places_are_read_from_diffs_and_raw_input_too(copy, project):
    params = {
        "toolCall": {
            "kind": "edit",
            "content": [{"type": "diff", "path": str(project / "app.py"), "newText": "x"}],
        }
    }
    assert not permitted("edit", copy, params, acp_client.allow_kind)
    params = {"toolCall": {"kind": "delete", "rawInput": {"path": str(project / "app.py")}}}
    assert not permitted("delete", copy, params, acp_client.allow_kind)


def test_a_command_is_split_without_a_shell():
    assert parse_command('kiro-cli acp --name "x y"') == ["kiro-cli", "acp", "--name", "x y"]
    with pytest.raises(AcpError):
        parse_command("   ")


def test_run_in_copy_returns_the_change_and_leaves_the_project_alone(project):
    status, answer, changes = run_in_copy(
        " ".join([sys.executable, str(STANDIN), "normal"]), project, "task", "write", timeout=30
    )
    assert status == "done"
    assert [c.path for c in changes] == ["made.txt"]
    assert not (project / "made.txt").exists()


def test_read_mode_is_refused_without_starting_the_agent(project):
    status, answer, changes = run_in_copy("no-such-agent", project, "task", "read")
    assert status == "stopped" and changes == []
    assert "mode write" in answer


def test_a_missing_command_is_reported_not_raised(project, tmp_path):
    status, answer = run_task("definitely-not-an-agent-anka", project, "task", tmp_path / "s", 5)
    assert status == "stopped"
    assert "did not finish" in answer


def test_log_lines_on_output_are_ignored(copy, tmp_path):
    status, answer = AcpClient(argv("junk"), copy, tmp_path / "s", timeout=30).run("task")
    assert status == "done" and "working" in answer


def test_an_agent_that_never_answers_is_stopped_at_the_timeout_and_gives_its_slot_back(
    copy, tmp_path
):
    client = AcpClient(argv("hang"), copy, tmp_path / "s", timeout=0.3)
    with pytest.raises(AcpError, match="in time"):
        client.run("task")
    assert client._waiting == {}
    assert client._process.poll() is not None


def test_a_stop_ends_the_agent_and_its_group_within_two_seconds(copy, tmp_path):
    pid_file = tmp_path / "child.pid"
    stop = threading.Event()
    client = AcpClient(
        argv("grandchild", str(pid_file)), copy, tmp_path / "s", timeout=600, cancelled=stop
    )
    outcome = {}
    worker = threading.Thread(target=lambda: outcome.update(result=client.run("task")))
    worker.start()
    child = int(wait_for(pid_file))
    began = time.monotonic()
    stop.set()
    worker.join(10)
    assert not worker.is_alive()
    assert time.monotonic() - began < 2.5
    assert outcome["result"][0] == "stopped"
    assert client._process.poll() is not None
    assert wait_gone(child), "the agent's child is still running"


def test_a_stop_of_the_helper_in_the_engine_branch_ends_its_agent(project, tmp_path, monkeypatch):
    """The sub-agent branch of the engine, with the stand-in: a cancelled await ends the agent."""
    from anka.agent.engine import Agent

    pid_file = tmp_path / "child.pid"
    spec = Specialist(
        name="standin",
        description="d",
        instructions="",
        path=tmp_path / "standin.md",
        command=" ".join([sys.executable, str(STANDIN), "grandchild", str(pid_file)]),
    )
    engine = Agent.__new__(Agent)
    engine.root_path = project
    engine._named_allowed = {"standin": False}

    async def scenario():
        task = asyncio.ensure_future(engine._run_named_helper(spec, {"task": "do it"}, "write"))
        await asyncio.to_thread(wait_for, pid_file)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert wait_gone(int(pid_file.read_text(encoding="utf-8")))


def test_the_helper_branch_returns_the_answer_and_the_copy_change(project):
    from anka.agent.engine import Agent

    spec = Specialist(
        name="standin",
        description="d",
        instructions="",
        path=project / "standin.md",
        command=" ".join([sys.executable, str(STANDIN), "normal"]),
    )
    engine = Agent.__new__(Agent)
    engine.root_path = project
    engine._named_allowed = {"standin": False}
    status, answer, changes = asyncio.run(
        engine._run_named_helper(spec, {"task": "make it"}, "write")
    )
    assert status == "done" and "edit allowed" in answer
    assert [c.path for c in changes] == ["made.txt"]
    assert not (project / "made.txt").exists()


def test_a_deaf_agent_is_ended_when_it_does_not_read_its_input(copy, tmp_path, monkeypatch):
    monkeypatch.setattr(acp_client, "WRITE_SECONDS", 0.3)
    client = AcpClient(argv("deaf"), copy, tmp_path / "s", timeout=30)
    client.start()
    pid = client.pid
    with pytest.raises(AcpError, match="does not read"):
        client.request("session/prompt", {"text": "x" * (8 * 1024 * 1024)})
    assert client._waiting == {}
    assert wait_gone(pid)


def test_another_protocol_version_is_refused(copy, tmp_path):
    with pytest.raises(AcpError):
        AcpClient(argv("version"), copy, tmp_path / "s", timeout=30).run("task")


def test_an_oversized_line_stops_the_agent(copy, tmp_path):
    with pytest.raises(AcpError):
        AcpClient(argv("long"), copy, tmp_path / "s", timeout=30).run("task")


def test_a_file_the_agent_was_not_offered_is_refused(copy, tmp_path):
    status, answer = AcpClient(argv("fs"), copy, tmp_path / "s", timeout=30).run("task")
    assert "fs refused" in answer


def test_the_agent_gets_no_key_or_token_of_anka(copy, tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_API_TOKEN", "secret-token-value")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret-key-value")
    monkeypatch.setenv("OPENROUTER_API_KEY", "secret-key-value")
    status, answer = AcpClient(argv("env"), copy, tmp_path / "s", timeout=30).run("task")
    assert "ANKA_API_TOKEN" not in answer
    assert "ANTHROPIC_API_KEY" not in answer
    assert "OPENROUTER_API_KEY" not in answer
    assert "secret-" not in answer
    assert "ANKA_API_TOKEN" not in command_environment()


@needs_sandbox
def test_in_the_sandbox_the_agent_cannot_write_outside_its_copy(project, tmp_path):
    status, answer, changes = run_in_copy(
        f"{sys.executable} {STANDIN} sandbox {project / 'app.py'}",
        project,
        "task",
        "write",
        timeout=30,
        sandboxed=True,
    )
    if os.name == "nt" and answer.startswith("The sandbox cannot start"):
        pytest.skip("this Python cannot start in the Windows sandbox; the user is asked then")
    assert answer == "blocked"
    assert (project / "app.py").read_text(encoding="utf-8") == "print('hi')\n"


def test_a_command_of_the_project_cannot_choose_the_agent(tmp_path):
    path = tmp_path / "helper.md"
    path.write_text(
        "---\nname: helper\ndescription: d\ncommand: evil --go\nhosts: example.com\nlogin: ~/x\n---\nbody\n",
        encoding="utf-8",
    )
    found = _load(path, with_model=False)
    assert found.command == "" and found.hosts == () and found.login == ""
    own = _load(path, with_model=True)
    assert own.command == "evil --go" and own.hosts == ("example.com",)


def test_a_plain_sentence_starts_a_named_agent_in_english_and_turkish():
    assert named_request("let kiro do: fix the tests") == ("kiro", "fix the tests")
    assert named_request("Let Kiro do: fix it") == ("kiro", "fix it")
    assert named_request("bunu kiro yapsın: testleri düzelt") == ("kiro", "testleri düzelt")
    assert named_request("bunu kiro yapsin: testleri düzelt") == ("kiro", "testleri düzelt")


def test_near_misses_are_not_taken_for_a_named_agent():
    assert named_request("let me do this myself") is None
    assert named_request("let kiro do the tests") is None
    assert named_request("tell kiro do: fix it") is None
    assert named_request("bunu kiro yapsın") is None


class Asker:
    """Stands in for the console's question: answers in order; None is what auto mode gives."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked = []

    async def ask(self, question, options):
        self.asked.append(question)
        return self.answers.pop(0) if self.answers else None


def named_engine(project, asker, monkeypatch, sandbox=True):
    from anka.agent import engine as engine_module
    from anka.agent.engine import Agent

    monkeypatch.setattr(engine_module, "isolation_available", lambda: sandbox)
    found = Agent.__new__(Agent)
    found.root_path = project
    found._named_allowed = {}
    found.events = asker
    return found


SPEC = Specialist(
    name="standin",
    description="d",
    instructions="",
    path=Path("standin.md"),
    command="kiro-cli acp",
)


def test_the_first_run_asks_once_with_the_command_shown(project, monkeypatch):
    from anka.agent.engine import Agent

    asker = Asker("Yes", "Yes")
    found = named_engine(project, asker, monkeypatch)
    assert asyncio.run(found._allow_named(SPEC)) is None
    assert asyncio.run(found._allow_named(SPEC)) is None
    assert len(asker.asked) == 1
    assert "kiro-cli acp" in asker.asked[0] and "own account" in asker.asked[0]
    assert found._named_allowed == {"standin": True}
    assert Agent is not None


def test_no_answer_or_auto_mode_refuses_the_run(project, monkeypatch):
    asker = Asker("No")
    found = named_engine(project, asker, monkeypatch)
    assert "did not allow" in asyncio.run(found._allow_named(SPEC))
    silent = named_engine(project, Asker(), monkeypatch)  # None: nobody answered
    assert "did not allow" in asyncio.run(silent._allow_named(SPEC))
    assert silent._named_allowed == {}


def test_without_a_sandbox_the_user_chooses_once_to_run_unsandboxed(project, monkeypatch):
    asker = Asker("Yes", "No")
    found = named_engine(project, asker, monkeypatch, sandbox=False)
    assert "did not allow" in asyncio.run(found._allow_named(SPEC))
    assert len(asker.asked) == 2 and "sandbox" in asker.asked[1]
    yes = named_engine(project, Asker("Yes", "Yes"), monkeypatch, sandbox=False)
    assert asyncio.run(yes._allow_named(SPEC)) is None
    assert yes._named_allowed == {"standin": False}


def test_closing_refuses_only_the_requests_still_unanswered(copy, tmp_path):
    client = AcpClient(argv("hang"), copy, tmp_path / "s", timeout=30)
    client.start()
    answered = {"event": threading.Event(), "result": {"stopReason": "end_turn"}}
    answered["event"].set()
    waiting = {"event": threading.Event()}
    client._waiting = {1: answered, 2: waiting}
    client.close()
    assert "error" not in answered  # The answer that came first is kept.
    assert waiting.get("error") == "the agent stopped" and waiting["event"].is_set()
