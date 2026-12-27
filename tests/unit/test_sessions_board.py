# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The window's sessions board: what is open elsewhere, what waits for a yes, started sessions."""

import json

import pytest

from anka.conversation import inbox, presence, talk_tools
from anka.conversation.session import ConversationSession, ConversationTurn, SessionManager
from anka.desktop import sessions_board
from anka.kernel.store import TaskStore


@pytest.fixture
def manager(tmp_path):
    return SessionManager(tmp_path / "sessions")


@pytest.fixture
def store(tmp_path):
    return TaskStore(tmp_path / "tasks.db")


@pytest.fixture
def alive(monkeypatch):
    monkeypatch.setattr(presence, "pid_alive", lambda pid: True)


def open_elsewhere(manager, session_id, pid, label):
    session = ConversationSession(session_id=session_id, workspace="/work/shop", title=label)
    session.add_turn(ConversationTurn("t", "a question", "an answer"))
    manager.save_session(session)
    folder = manager.storage_dir / presence.FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{pid}.json").write_text(
        json.dumps({"pid": pid, "session": session_id, "since": 100.0, "doing": ""})
    )


def test_the_board_lists_others_open_here_excluded(manager, store, tmp_path, alive):
    open_elsewhere(manager, "session-b", 4242, "Testler")
    open_elsewhere(manager, "session-c", 4243, "Belgeler")
    data = sessions_board.board(manager, "session-a", {"session-c"}, store)
    assert [item["session"] for item in data["open"]] == ["session-b"]
    assert data["open"][0]["label"] == "Testler" and data["open"][0]["project"] == "shop"
    assert data["cards"] == [] and data["work"] == [] and data["started"] == []


def test_questions_and_answers_are_cards_and_work_waits_for_a_yes(manager, store, tmp_path, alive):
    open_elsewhere(manager, "session-b", 4242, "Testler")
    inbox.send(manager, "session-b", "session-a", "answer", "Şifre alanında hata")
    work = inbox.send(manager, "session-b", "session-a", "work", "README yaz")
    data = sessions_board.board(manager, "session-a", set(), store)
    assert [card["text"] for card in data["cards"]] == ["Şifre alanında hata"]
    assert data["cards"][0]["label"] == "Testler"
    assert [
        item["text"] for item in data["work"]
    ] == []  # Work is held only once the inbox moved it.
    inbox.hold_work(manager, "session-a")
    data = sessions_board.board(manager, "session-a", set(), store)
    assert [item["id"] for item in data["work"]] == [work["id"]]
    answer = sessions_board.answer_work(manager, "session-a", work["id"], True)
    assert answer == {"text": "README yaz"}  # The words go to the message box; the user sends them.
    assert sessions_board.board(manager, "session-a", set(), store)["work"] == []


def test_a_no_refuses_the_work_and_nothing_starts(manager, store, tmp_path, alive):
    work = inbox.send(manager, "session-b", "session-a", "work", "sil her şeyi")
    inbox.hold_work(manager, "session-a")
    assert sessions_board.answer_work(manager, "session-a", work["id"], False) == {"text": ""}
    assert sessions_board.board(manager, "session-a", set(), store)["work"] == []


def test_started_sessions_show_their_state_and_a_stop_is_only_for_their_own(
    manager, store, tmp_path, alive
):
    mine = talk_tools.start(manager, "session-a", tmp_path, "Belge", "README", 0.5, store)
    other = store.submit(tmp_path, "someone else's", 0.5)
    rows = sessions_board.board(manager, "session-a", set(), store)["started"]
    assert rows == [{"id": mine, "title": "Belge", "status": "queued"}]
    assert sessions_board.stop(manager, "session-a", mine, store) == "cancelled"
    with pytest.raises(ValueError):
        sessions_board.stop(manager, "session-a", other.id, store)
