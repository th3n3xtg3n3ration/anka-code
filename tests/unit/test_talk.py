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


async def test_a_turn_without_messages_sends_what_it_did_before(project):
    agent, gateway, _events = make(project, call("list_files"), "Done.")
    await agent.run("go", model=MODEL)
    assert texts(gateway.requests[0]) == ["go"]
    assert all("[Note" not in text for request in gateway.requests for text in texts(request))
    roles = [item.role.value for item in gateway.requests[1].messages]
    assert roles == ["user", "assistant", "tool"]  # The request, the call, its result: no notes.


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
