# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
""" "After this one": the user's words are queued after a task this conversation started."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from anka.desktop import sessions_board


class Store:
    def __init__(self):
        self.calls = []

    def submit(self, workspace, description, budget, after=""):
        self.calls.append((workspace, description, budget, after))
        return SimpleNamespace(id="7")


@pytest.fixture
def started(monkeypatch):
    # The file of started tasks is read here as the board reads it: task 3 was started by "mine".
    monkeypatch.setattr(
        sessions_board.talk_tools,
        "started_titles",
        lambda manager, own: {"3": "tests"} if own == "mine" else {},
    )


def test_the_words_are_queued_after_a_task_this_conversation_started(started):
    store = Store()
    queued = sessions_board.after(None, "mine", store, Path("/w"), "3", "  run the tests  ")
    assert queued == "7"
    assert store.calls == [(Path("/w"), "run the tests", 5.0, "3")]


def test_a_task_another_conversation_started_is_refused_and_nothing_is_queued(started):
    store = Store()
    with pytest.raises(ValueError):
        sessions_board.after(None, "someone-else", store, Path("/w"), "3", "run it")
    assert store.calls == []


def test_an_empty_task_is_refused_and_nothing_is_queued(started):
    store = Store()
    with pytest.raises(ValueError):
        sessions_board.after(None, "mine", store, Path("/w"), "3", "   ")
    assert store.calls == []


def test_the_page_has_the_after_this_one_box_and_keeps_its_words():
    script = (Path(__file__).resolve().parents[2] / "anka/desktop/page/app.js").read_text(
        encoding="utf-8"
    )
    assert "call('session_after'" in script
    assert "state.boardAfter.text = event.target.value" in script
