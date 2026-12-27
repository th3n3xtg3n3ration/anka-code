# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Open conversations of every console and window: the presence files, and the plain sentences."""

import json
import os
import stat

import pytest

from anka.cli.plain_words import pick
from anka.conversation import presence
from anka.conversation.session import ConversationSession, ConversationTurn, SessionManager


def conversation(manager, session_id, workspace, prompt="a question", title=""):
    session = ConversationSession(session_id=session_id, workspace=workspace, title=title)
    session.add_turn(ConversationTurn("t", prompt, "an answer"))
    manager.save_session(session)
    return session


@pytest.fixture
def manager(tmp_path):
    return SessionManager(tmp_path / "sessions")


@pytest.fixture
def alive(monkeypatch):
    """Only the processes named here count as running; a real pid is never needed."""
    running = {os.getpid(), 4242, 4343}
    monkeypatch.setattr(presence, "pid_alive", lambda pid: pid in running)
    return running


def write_record(manager, pid, session_id, since=100.0, doing=""):
    folder = manager.storage_dir / presence.FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    data = {"pid": pid, "session": session_id, "since": since, "doing": doing}
    (folder / f"{pid}.json").write_text(json.dumps(data), encoding="utf-8")


def test_an_announced_conversation_is_listed_as_this_one(manager, alive):
    conversation(manager, "session-a", "/p", title="Login tests")
    presence.announce(manager, "session-a")
    [item] = presence.live(manager)
    assert item.session_id == "session-a" and item.own
    assert item.label == "Login tests" and item.project == "/p"
    assert not item.busy


def test_what_a_conversation_does_is_one_line_and_cut(manager, alive):
    conversation(manager, "session-a", "/p")
    presence.announce(manager, "session-a", "fix\nthe\n" + "x" * 300)
    [item] = presence.live(manager)
    assert "\n" not in item.doing and len(item.doing) <= presence.MAX_DOING
    assert item.busy


def test_the_same_conversation_keeps_its_start_when_it_gets_work(manager, alive):
    conversation(manager, "session-a", "/p")
    presence.announce(manager, "session-a")
    first = presence.live(manager)[0].since
    presence.announce(manager, "session-a", "run tests")
    assert presence.live(manager)[0].since == first


def test_another_process_is_listed_and_a_dead_one_is_removed(manager, alive):
    conversation(manager, "session-b", "/q")
    conversation(manager, "session-c", "/q")
    write_record(manager, 4242, "session-b", doing="write docs")
    write_record(manager, 999991, "session-c")  # Not in the running set: it has ended.
    listed = {item.session_id: item for item in presence.live(manager)}
    assert set(listed) == {"session-b"}
    assert listed["session-b"].busy and not listed["session-b"].own
    assert not (manager.storage_dir / presence.FOLDER / "999991.json").exists()


def test_the_newer_claim_wins_when_two_processes_hold_one_conversation(manager, alive):
    conversation(manager, "session-b", "/q")
    write_record(manager, 4242, "session-b", since=100.0)
    write_record(manager, 4343, "session-b", since=200.0, doing="newer")
    [item] = presence.live(manager)
    assert item.pid == 4343 and item.doing == "newer"


def test_damaged_or_hostile_records_are_ignored(manager, alive):
    conversation(manager, "session-b", "/q")
    folder = manager.storage_dir / presence.FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "4242.json").write_text("{not json", encoding="utf-8")
    (folder / "4343.json").write_text(json.dumps({"pid": "x", "session": "session-b"}))
    write_record(manager, 4242, "../../etc")  # A name that is no conversation: never read.
    assert presence.live(manager) == []


def test_a_conversation_that_is_gone_is_listed_by_its_id(manager, alive):
    write_record(manager, 4242, "session-missing")
    [item] = presence.live(manager)
    assert item.label == "session-missing" and item.project == ""


def test_retire_removes_only_this_process_file(manager, alive):
    conversation(manager, "session-a", "/p")
    conversation(manager, "session-b", "/p")
    presence.announce(manager, "session-a")
    write_record(manager, 4242, "session-b")
    presence.retire(manager)
    assert [item.session_id for item in presence.live(manager)] == ["session-b"]


@pytest.mark.skipif(os.name == "nt", reason="Windows has no file modes")
def test_the_presence_file_is_only_for_its_owner(manager, alive):
    conversation(manager, "session-a", "/p")
    presence.announce(manager, "session-a")
    path = manager.storage_dir / presence.FOLDER / f"{os.getpid()}.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


@pytest.mark.parametrize(
    "line,expected",
    [
        ("which sessions are open", ("sessions_list", "")),
        ("what conversations are open now", ("sessions_list", "")),
        ("hangi oturumlar açık", ("sessions_list", "")),
        ("açık konuşmaları göster", ("sessions_list", "")),
    ],
)
def test_the_plain_sentences_list_the_open_conversations(line, expected):
    assert pick(line) == expected


@pytest.mark.parametrize(
    "line",
    ["open a session for the login tests", "start a session for the login tests", "sessions"],
)
def test_near_misses_are_not_the_list(line):
    assert pick(line) != ("sessions_list", "")


def test_a_name_is_a_number_a_title_or_a_project(manager, alive):
    conversation(manager, "session-b", "/work/tests-repo", title="Login tests")
    write_record(manager, 4242, "session-b")
    items = presence.live(manager)
    assert [i.session_id for i in presence.match(items, "1")] == ["session-b"]
    assert [i.session_id for i in presence.match(items, "login tests")] == ["session-b"]
    assert [i.session_id for i in presence.match(items, "tests-repo")] == ["session-b"]
    assert presence.match(items, "2") == []
