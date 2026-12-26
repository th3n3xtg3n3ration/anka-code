# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Results that are cut or left out of the conversation stay reachable, by a call the mark names."""

import os
import re
import stat

import pytest

from anka.agent import engine, tools
from anka.conversation import session as session_module
from anka.conversation.session import SessionManager
from anka.protocols.messages import MessageRole
from tests.scripted import MODEL, call
from tests.unit.test_agent import make, project  # noqa: F401  (the fixture)

KEPT = re.compile(r"saved:([0-9a-f]{8})")


def kept_id(request):
    """The id of the newest kept result that the last tool result names."""
    results = [item.content for item in request.messages if item.role is MessageRole.TOOL]
    return KEPT.search(results[-1]).group(1)


@pytest.fixture
def small_results(monkeypatch, project):  # noqa: F811
    monkeypatch.setattr(tools, "MAX_RESULT_CHARS", 2_000)
    (project / "log.txt").write_text(
        "\n".join(f"hit {number} " + "x" * 50 for number in range(150)), encoding="utf-8"
    )
    return project


async def test_a_cut_result_is_kept_whole_and_the_mark_names_the_call(small_results):
    agent, gateway, _events = make(small_results, call("search", pattern="hit"), "Done.")
    await agent.run("find the hits", model=MODEL)
    mark = gateway.results()[0]
    assert "characters left out" in mark and len(mark) <= 2_000 + 200
    found = KEPT.search(mark).group(1)
    assert f'read_file with path "saved:{found}"' in mark
    stored = agent.sessions.read_result(found)
    assert "log.txt:100: hit 99 " in stored and len(stored) > 2_000


async def test_the_missing_part_is_read_with_the_named_call(small_results):
    def read_the_middle(request):
        return [call("read_file", path=f"saved:{kept_id(request)}", start=100, end=100)]

    replies = [call("search", pattern="hit"), read_the_middle, "Done."]
    agent, gateway, _events = make(small_results, *replies)
    await agent.run("find the hits", model=MODEL)
    assert "hit 99 " in gateway.results()[-1]


async def test_a_result_left_out_of_the_conversation_is_kept(project, monkeypatch):  # noqa: F811
    monkeypatch.setattr(engine, "LEAVE_OUT_CHARS", 1)
    for number in range(20):
        (project / f"f{number}.txt").write_text(f"{number} " * 2_000, encoding="utf-8")
    steps = [call("read_file", path=f"f{number}.txt") for number in range(20)]
    agent, gateway, _events = make(project, *steps, "Done.", window=1_000_000)
    await agent.run("read all", model=MODEL)
    first = next(item for item in gateway.requests[-1].messages if item.role is MessageRole.TOOL)
    assert "left out here" in first.content
    found = KEPT.search(first.content).group(1)
    assert "1: 0 0 0" in agent.sessions.read_result(found)
    assert found in [item.metadata.get("saved") for item in agent.messages]


def test_only_this_sessions_results_can_be_read(tmp_path):
    from anka.conversation.session import SessionManager

    manager = SessionManager(tmp_path)
    found = manager.keep_result("token: abcdef123456 and sk-ant-abcdefghijklmnop")
    stored = manager.read_result(found)
    assert "abcdef123456" not in stored and "sk-ant-abcdefghijklmnop" not in stored
    assert manager.read_result("../" + found) is None
    assert manager.read_result("0" * 8) is None
    manager.remove(manager.get_or_create_session().session_id)
    assert manager.read_result(found) is None


async def test_an_unknown_kept_result_is_an_error_not_a_file(project):  # noqa: F811
    replies = [call("read_file", path="saved:01234567"), "Done."]
    agent, gateway, _events = make(project, *replies)
    await agent.run("look", model=MODEL)
    assert "no kept result" in gateway.results()[-1]


async def test_kept_results_are_there_after_a_restart(project):  # noqa: F811
    from anka.agent.engine import Agent
    from tests.scripted import ScriptedGateway
    from tests.unit.test_agent import Recorder

    agent, _gateway, _events = make(project, "Hi.")
    await agent.run("hi", model=MODEL)
    found = agent.sessions.keep_result("a long result, kept")
    again = Agent(ScriptedGateway(), project, Recorder(answers=[]))
    again.resume(agent.sessions.get_or_create_session().session_id)
    assert again.sessions.read_result(found) == "a long result, kept"


@pytest.mark.skipif(os.name == "nt", reason="Windows has no Unix file modes")
def test_kept_results_and_their_folders_are_as_closed_as_the_conversation(tmp_path):
    manager = SessionManager(tmp_path)
    found = manager.keep_result("a long result")
    manager.save_compactions(
        manager.get_or_create_session().session_id, [{"messages": [], "points": []}]
    )
    session_file = tmp_path / f"{manager.get_or_create_session().session_id}.json"
    folder = manager.session_folder(manager.get_or_create_session().session_id)
    results = folder / "results"
    assert stat.S_IMODE(session_file.stat().st_mode) == 0o600
    assert stat.S_IMODE((results / f"{found}.txt").stat().st_mode) == 0o600
    assert stat.S_IMODE(results.stat().st_mode) == 0o700
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE((folder / "compactions.json").stat().st_mode) == 0o600


def test_a_fork_takes_the_kept_results_its_marks_point_to(tmp_path):
    manager = SessionManager(tmp_path)
    original = manager.get_or_create_session().session_id
    found = manager.keep_result("the whole of a long result")
    copy = manager.fork()
    assert copy.session_id != original
    assert manager.read_result(found) == "the whole of a long result"
    assert (manager.session_folder(original) / "results" / f"{found}.txt").is_file()


def test_the_oldest_kept_results_go_first_when_all_of_them_are_too_big(tmp_path, monkeypatch):
    monkeypatch.setattr(session_module, "MAX_KEPT_TOTAL_BYTES", 2_500)
    manager = SessionManager(tmp_path)
    first = manager.keep_result("a" * 1_000)
    second = manager.keep_result("b" * 1_000)
    folder = manager.session_folder(manager.get_or_create_session().session_id) / "results"
    os.utime(folder / f"{first}.txt", (1_000, 1_000))
    os.utime(folder / f"{second}.txt", (2_000, 2_000))
    third = manager.keep_result("c" * 1_000)
    assert not (folder / f"{first}.txt").exists()
    assert (folder / f"{second}.txt").exists()
    assert (folder / f"{third}.txt").exists()
