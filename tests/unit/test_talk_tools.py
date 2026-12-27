# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The model's two tools for other open conversations: asked first, questions only, never sent on."""

import asyncio
import json
import os
import time
from types import SimpleNamespace

import pytest

from anka.conversation import inbox, presence, talk_tools
from anka.conversation.session import ConversationSession, ConversationTurn, SessionManager


@pytest.fixture
def manager(tmp_path):
    return SessionManager(tmp_path / "sessions")


@pytest.fixture
def alive(monkeypatch):
    running = {os.getpid(), 4242}
    monkeypatch.setattr(presence, "pid_alive", lambda pid: pid in running)
    return running


def open_session(manager, session_id, workspace, title="", doing="", pid=4242):
    session = ConversationSession(session_id=session_id, workspace=workspace, title=title)
    session.add_turn(ConversationTurn("t", "a question", "an answer"))
    manager.save_session(session)
    folder = manager.storage_dir / presence.FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{pid}.json").write_text(
        json.dumps({"pid": pid, "session": session_id, "since": 100.0, "doing": doing})
    )


def ask_with(answer):
    calls = []

    async def ask(question, options):
        calls.append((question, options))
        return answer

    return ask, calls


def run(coro):
    return asyncio.run(coro)


def test_nothing_is_offered_when_no_other_conversation_is_open(manager, alive):
    talk = talk_tools.Talk(manager, "session-a", lambda: False)
    assert talk.offered() is False and talk.list_text() == "No other conversation is open now."


def test_the_list_names_each_other_conversation_with_its_state(manager, alive):
    open_session(manager, "session-b", "/work/docs", title="Docs", doing="write README")
    talk = talk_tools.Talk(manager, "session-a", lambda: False)
    assert talk.offered() is True
    assert talk.list_text() == "1. Docs · docs · working: write README"


def test_the_first_question_to_a_conversation_is_asked_about_then_sent(manager, alive):
    open_session(manager, "session-b", "/work/tests", title="Tests")
    talk = talk_tools.Talk(manager, "session-a", lambda: False)
    ask, calls = ask_with("yes")
    text = run(talk.message({"session": "tests", "question": "why does login fail?"}, ask))
    assert text.startswith("Sent.")
    assert "Tests" in calls[0][0] and calls[0][1] == ["yes", "no"]
    [got] = inbox.take(manager, "session-b")
    assert got.message["kind"] == "ask" and got.message["from"] == "session-a"
    run(talk.message({"session": "1", "question": "and the cache?"}, ask))
    assert len(calls) == 1  # Allowed once for this conversation: not asked again.


def test_a_no_sends_nothing(manager, alive):
    open_session(manager, "session-b", "/work/tests", title="Tests")
    talk = talk_tools.Talk(manager, "session-a", lambda: False)
    ask, _ = ask_with("no")
    assert run(talk.message({"session": "1", "question": "q"}, ask)).startswith("Not sent")
    assert inbox.take(manager, "session-b") == []


def test_no_message_is_sent_after_text_of_another_conversation_came_in(manager, alive):
    open_session(manager, "session-b", "/work/tests", title="Tests")
    talk = talk_tools.Talk(manager, "session-a", lambda: True)
    ask, calls = ask_with("yes")
    text = run(talk.message({"session": "1", "question": "send on"}, ask))
    assert text.startswith("Not sent") and calls == []


def test_a_name_that_is_missing_or_shared_is_refused(manager, alive):
    open_session(manager, "session-b", "/work/tests", title="Tests")
    talk = talk_tools.Talk(manager, "session-a", lambda: False)
    ask, _ = ask_with("yes")
    assert "no other open conversation" in run(
        talk.message({"session": "nope", "question": "q"}, ask)
    )
    assert "more than one" not in run(talk.message({"session": "tests", "question": "q"}, ask))


def test_a_long_question_is_refused(manager, alive):
    open_session(manager, "session-b", "/work/tests", title="Tests")
    talk = talk_tools.Talk(manager, "session-a", lambda: False)
    ask, _ = ask_with("yes")
    text = run(talk.message({"session": "1", "question": "x" * (talk_tools.MAX_QUESTION + 1)}, ask))
    assert text.startswith("Not sent") and "longer" in text


def test_the_tool_has_no_way_to_send_work(manager, alive):
    assert "work" not in talk_tools.MESSAGE_SPEC["parameters"]["properties"]
    assert set(talk_tools.MESSAGE_SPEC["parameters"]["properties"]) == {"session", "question"}


from anka.kernel.store import TaskStore  # noqa: E402


@pytest.fixture
def store(tmp_path):
    return TaskStore(tmp_path / "tasks.db")


def test_a_started_session_is_queued_in_the_project_and_its_money_is_counted(
    manager, store, tmp_path
):
    workspace = tmp_path / "proj"
    workspace.mkdir()
    task = talk_tools.start(manager, "session-a", workspace, "Docs", "write the README", 1.0, store)
    record = store.get(task)
    assert record.status == "queued" and record.budget_usd == 1.0
    assert "Docs: write the README" in record.description
    assert talk_tools.started_ids(manager, "session-a") == [task]
    with pytest.raises(ValueError, match="more than 2"):
        talk_tools.start(manager, "session-a", workspace, "Big", "x", 2.5, store)
    talk_tools.start(manager, "session-a", workspace, "Two", "x", 2.0, store)  # 1 + 2 = 3 dollars
    talk_tools.start(manager, "session-a", workspace, "Three", "x", 2.0, store)  # 5 dollars
    with pytest.raises(ValueError, match="would pass 5"):
        talk_tools.start(manager, "session-a", workspace, "Over", "x", 1.5, store)


def test_the_fifth_start_from_one_conversation_is_refused(manager, store, tmp_path):
    workspace = tmp_path / "proj"
    workspace.mkdir()
    for number in range(talk_tools.MAX_STARTED):
        talk_tools.start(manager, "session-a", workspace, f"t{number}", "w", 0.5, store)
    with pytest.raises(ValueError, match="already"):
        talk_tools.start(manager, "session-a", workspace, "t9", "w", 0.5, store)


def test_a_conversation_can_only_stop_what_it_started(manager, store, tmp_path):
    workspace = tmp_path / "proj"
    workspace.mkdir()
    mine = talk_tools.start(manager, "session-a", workspace, "mine", "w", 0.5, store)
    theirs = store.submit(workspace, "someone else's work", 0.5)
    assert talk_tools.stop(manager, "session-a", mine, store) == "cancelled"
    with pytest.raises(ValueError, match="did not start"):
        talk_tools.stop(manager, "session-a", theirs.id, store)
    assert store.get(theirs.id).status == "queued"


def test_a_model_start_waits_for_the_user_and_a_no_queues_nothing(manager, store, tmp_path):
    open_session_ws = tmp_path / "proj"
    open_session_ws.mkdir()
    talk = talk_tools.Talk(manager, "session-a", lambda: False, open_session_ws)
    ask, calls = ask_with("no")
    text = run(talk.start_for_model({"title": "T", "work": "delete everything"}, ask, store))
    assert text.startswith("Not started") and calls and calls[0][1] == ["yes", "no"]
    assert talk_tools.started_ids(manager, "session-a") == []
    assert store.recent(0) == []


def test_a_model_start_with_text_from_another_conversation_is_refused(manager, store, tmp_path):
    talk = talk_tools.Talk(manager, "session-a", lambda: True, tmp_path)
    ask, calls = ask_with("yes")
    assert run(talk.start_for_model({"title": "T", "work": "w"}, ask, store)).startswith(
        "Not started"
    )
    assert calls == []


def test_a_session_is_stopped_or_renamed_by_its_name_only_when_started_here(
    manager, store, tmp_path
):
    workspace = tmp_path / "proj"
    workspace.mkdir()
    docs = talk_tools.start(manager, "session-a", workspace, "Docs", "write the README", 0.5, store)
    tests = talk_tools.start(manager, "session-a", workspace, "Login tests", "fix", 0.5, store)
    assert talk_tools.session_named(manager, "session-a", "docs") == docs
    assert talk_tools.session_named(manager, "session-a", "login") == tests
    with pytest.raises(ValueError, match="no session with that name"):
        talk_tools.session_named(manager, "session-a", "release")
    talk_tools.rename(manager, "session-a", "docs", "Belgeler")
    assert talk_tools.started_titles(manager, "session-a")[docs] == "Belgeler"
    assert talk_tools.session_named(manager, "session-a", "belgeler") == docs
    with pytest.raises(ValueError, match="did not start"):
        talk_tools.rename(manager, "session-a", "task-someone", "x")
    other = store.submit(workspace, "someone else's", 0.5)
    with pytest.raises(ValueError, match="did not start"):
        talk_tools.stop(manager, "session-a", other.id, store)
    assert talk_tools.stop(manager, "session-a", "Belgeler", store) == "cancelled"
    assert store.get(docs).status == "cancelled"


def test_a_list_file_from_before_names_still_reads(manager):
    path = talk_tools._started_file(
        manager, "session-a"
    )  # The old file was a plain list of numbers.
    path.write_text('["task-old"]', encoding="utf-8")
    assert talk_tools.started_ids(manager, "session-a") == ["task-old"]


def test_a_broadcast_question_reaches_each_open_conversation_and_counts_the_refusals(
    manager, alive
):
    alive.add(4243)
    open_session(manager, "session-b", "/work/docs", title="Docs")
    open_session(manager, "session-c", "/work/tests", title="Tests", pid=4243)
    targets = presence.live(manager)
    result = talk_tools.broadcast(manager, "session-a", targets, "who changed the login?")
    assert result["sent"] == 2 and result["refused"] == []
    again = talk_tools.broadcast(manager, "session-a", targets, "who changed the login?")
    assert again["sent"] == 0 and len(again["refused"]) == 2  # The same question is not sent twice.


def test_the_joint_summary_has_one_line_per_conversation_made_by_the_program(manager, alive):
    alive.add(4243)
    open_session(manager, "session-b", "/work/docs", title="Docs")
    open_session(manager, "session-c", "/work/tests", title="Tests", pid=4243)
    targets = presence.live(manager)
    talk_tools.broadcast(manager, "session-a", targets, "who changed the login?")
    lines = talk_tools.broadcast_lines(manager, "session-a")
    assert len(lines) == 2 and all(line.endswith("no answer yet") for line in lines)
    [asked] = inbox.take(manager, "session-b")  # Answered by the Docs conversation.
    inbox.answer(
        manager,
        "session-b",
        [asked],
        SimpleNamespace(status="done", text="Ayşe changed it.\nYesterday."),
    )
    lines = talk_tools.broadcast_lines(manager, "session-a")
    assert any(line.startswith("Docs: Ayşe changed it. Yesterday.") for line in lines)
    assert any(line.endswith("no answer yet") for line in lines)


def test_the_summary_comes_once_when_the_last_answers_or_after_ten_minutes(manager, alive):
    alive.add(4243)
    open_session(manager, "session-b", "/work/docs", title="Docs")
    open_session(manager, "session-c", "/work/tests", title="Tests", pid=4243)
    talk_tools.broadcast(manager, "session-a", presence.live(manager), "who changed the login?")
    assert (
        talk_tools.broadcast_block(manager, "session-a", now=time.time()) == []
    )  # Waiting for both.
    [asked] = inbox.take(manager, "session-b")
    inbox.answer(manager, "session-b", [asked], SimpleNamespace(status="done", text="Ayşe."))
    later = time.time() + 1
    assert talk_tools.broadcast_block(manager, "session-a", now=later) == []  # One still silent.
    assert (
        talk_tools.broadcast_block(manager, "session-a", now=later + talk_tools.BROADCAST_WAIT)
        != []
    )
    assert (
        talk_tools.broadcast_block(manager, "session-a", now=later + 2 * talk_tools.BROADCAST_WAIT)
        == []
    )
    assert len(talk_tools.broadcast_lines(manager, "session-a")) == 2  # /broadcast still shows it.
