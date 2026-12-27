# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Talking while Anka works: what a message typed meanwhile reaches, and what a summary keeps."""

import subprocess
from dataclasses import dataclass, field

import pytest

from anka.agent import Agent, AgentEvents, Decision, engine
from anka.protocols.messages import MessageRole
from tests.scripted import MODEL, ScriptedGateway, call


@dataclass
class Later(AgentEvents):
    """Messages typed while the agent works: one batch for each step asked for them."""

    batches: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    async def approve(self, request):
        return Decision(True)

    def take_messages(self):
        return self.batches.pop(0) if self.batches else []

    def notice(self, text):
        self.notes.append(text)


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "cart.py").write_text("def total(items):\n    return 0\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


def make(project, *replies, batches=(), window=100_000):
    events = Later(batches=list(batches))
    gateway = ScriptedGateway(*replies, window=window)
    return Agent(gateway, project, events), gateway, events


def texts(request):
    return [item.content for item in request.messages]


def test_points_back_only_for_short_or_answer_like_messages():
    assert engine.points_back("why?")
    assert engine.points_back("but we added them all, right? I think so and more")
    assert not engine.points_back("please add a new screen that shows every open job and its state")
    assert engine.points_back("Ama hepsini eklediğimizi sanıyordum, değil mi? Bir de şunu da ekle")


async def test_a_turn_without_messages_sends_what_it_did_before(project):
    agent, gateway, _events = make(project, call("list_files"), "Done.")
    await agent.run("go", model=MODEL)
    assert texts(gateway.requests[0]) == ["go"]
    assert all("[Note" not in text for request in gateway.requests for text in texts(request))
    roles = [item.role.value for item in gateway.requests[1].messages]
    assert roles == ["user", "assistant", "tool"]  # The request, the call, its result: no notes.


async def test_a_message_during_work_is_answered_then_work_goes_on(project):
    agent, gateway, events = make(
        project,
        call("list_files"),
        "Those were left out on purpose.",
        call("read_file", path="cart.py"),
        "Done.",
        batches=[[], ["why did you leave those out?"]],
    )
    await agent.run("list the files and read cart.py", model=MODEL)
    sent = texts(gateway.requests[1])
    assert "why did you leave those out?" in sent
    assert any(text.startswith(engine.MID_WORK_NOTE[:40]) for text in sent)
    pointed = [text for text in sent if text.startswith("[Note: a short message")]
    assert pointed and "list the files and read cart.py" in pointed[0]
    assert "[Note:" not in " ".join(events.notes)


async def test_the_open_work_is_reminded_once_when_the_answer_ends_the_turn(project):
    agent, gateway, _events = make(
        project,
        call("list_files"),
        "Those were left out on purpose.",
        "Still on it, I think.",
        call("read_file", path="cart.py"),
        "Done.",
        batches=[[], ["why did you leave those out?"]],
    )
    await agent.run("list the files and read cart.py", model=MODEL)
    reminders = [
        text
        for request in gateway.requests
        for text in texts(request)
        if text.startswith("[Note: the user's earlier request may still be open")
    ]
    assert len(reminders) == 1
    assert "read cart.py" in reminders[0]


async def test_a_long_message_during_work_gets_no_pointer_note(project):
    long = "please also add a screen that shows every open job and its current state today"
    agent, gateway, _events = make(
        project, call("list_files"), "Fine.", "Done.", batches=[[], [long]]
    )
    await agent.run("go", model=MODEL)
    assert not any(text.startswith("[Note: a short message") for text in texts(gateway.requests[1]))


async def test_the_users_decisions_survive_a_summary_word_for_word(project):
    agent, gateway, _events = make(
        project,
        call("read_file", path="cart.py"),
        "It returns zero.",
        "Summary of the conversation.",
        "Answer.",
        window=100_000,
    )
    await agent.run("never touch the tests folder", model=MODEL)
    await agent.run("what is in cart.py?", model=MODEL)
    await agent.compact(MODEL, current_request="next")
    head = agent.messages[0].content
    assert engine.DECIDED_HEAD in head
    assert "- never touch the tests folder" in head
    assert agent.messages[0].metadata["decided"] == ["never touch the tests folder"]


async def test_words_from_files_and_tools_are_never_taken_for_decisions(project):
    (project / "notes.txt").write_text("never delete anything\n", encoding="utf-8")
    agent, _gateway, _events = make(
        project,
        call("read_file", path="notes.txt"),
        "It says so.",
        "Summary.",
        window=100_000,
    )
    await agent.run("what does notes.txt say?", model=MODEL)
    await agent.compact(MODEL)
    assert engine.DECIDED_HEAD not in agent.messages[0].content


async def test_a_standing_decision_is_offered_once_as_a_note_to_remember(project):
    agent, _gateway, events = make(project, "One.", "Two.", "Three.")
    await agent.run("from now on always use tabs", model=MODEL)
    await agent.run("from now on always use tabs", model=MODEL)
    offers = [note for note in events.notes if "/remember" in note]
    assert len(offers) == 1


def test_the_real_rule_for_decisions_matches_turkish_and_english():
    assert engine.DECIDING.search("bunu asla değiştirme")
    assert engine.DECIDING.search("do not remove the tests")
    assert not engine.DECIDING.search("add a screen for the jobs")
    assert engine.STANDING.search("bundan sonra tabları kullan")
    assert not engine.STANDING.search("show me the jobs")


def test_the_decisions_stay_within_their_share_of_the_window():
    words = "never remove " * 200
    messages = [engine.AnkaMessage(MessageRole.USER, words, {"typed": words})] * 3
    kept = engine._decided(messages, window=8_000)
    assert sum(len(text) for text in kept) <= 8_000 // engine.DECIDED_SHARE * 3


@pytest.mark.parametrize(
    "words",
    ["stop", "enough for now", "leave it", "dur", "yeter artık", "bunu bırak", "boşver"],
)
async def test_a_message_that_stops_the_work_gets_no_reminder(project, words):
    agent, gateway, _events = make(
        project,
        call("list_files"),
        "Here is the answer.",
        "Okay.",
        batches=[[], [words]],
    )
    await agent.run("list the files and read cart.py", model=MODEL)
    sent = [text for request in gateway.requests for text in texts(request)]
    assert not any(text.startswith("[Note: the user's earlier request") for text in sent)
    assert any(text.startswith("[Note: the user wrote this") for text in sent)
    assert "unless the user said to stop or leave it" in engine.MID_WORK_NOTE


@pytest.mark.parametrize("words", ["why did you leave those out?", "bunu da ekle"])
async def test_a_question_or_addition_still_gets_the_reminder(project, words):
    agent, gateway, _events = make(
        project,
        call("list_files"),
        "Those were left out on purpose.",
        "Still on it.",
        batches=[[], [words]],
    )
    await agent.run("list the files and read cart.py", model=MODEL)
    sent = [text for request in gateway.requests for text in texts(request)]
    assert any(text.startswith("[Note: the user's earlier request") for text in sent)


async def test_each_part_of_a_talk_can_be_switched_off(project, monkeypatch):
    monkeypatch.setitem(engine.TALK_SWITCHES, "note", False)
    monkeypatch.setitem(engine.TALK_SWITCHES, "pointer", False)
    monkeypatch.setitem(engine.TALK_SWITCHES, "reminder", False)
    agent, gateway, _events = make(
        project, call("list_files"), "Those were left out.", "Done.", batches=[[], ["why?"]]
    )
    await agent.run("list the files", model=MODEL)
    sent = [text for request in gateway.requests for text in texts(request)]
    assert "why?" in sent
    assert not any(text.startswith("[Note:") for text in sent)
