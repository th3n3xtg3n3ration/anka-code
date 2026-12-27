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


# A stop word, a question, and words for the request, typed while the work goes on ----------


async def test_a_stop_word_ends_the_turn_before_any_model_is_asked(project):
    agent, gateway, events = make(project, "never asked", batches=[["enough"]])
    report = await agent.run("go", model=MODEL)
    assert gateway.requests == []  # Nothing is sent: the word stops the turn at once.
    assert report.status == "stopped"
    assert [item.role for item in agent.messages] == [MessageRole.USER]  # What was done is kept.
    assert "Stopped at your word. What was done is kept." in events.notes


async def test_a_stop_word_after_a_step_keeps_the_step_and_asks_no_more(project):
    agent, gateway, _events = make(
        project, call("list_files"), "never asked", batches=[[], ["stop"]]
    )
    report = await agent.run("go", model=MODEL)
    assert report.status == "stopped" and len(gateway.requests) == 1
    assert [item.role.value for item in agent.messages] == ["user", "assistant", "tool"]


async def test_a_longer_message_with_a_stop_word_is_an_order(project):
    agent, gateway, _events = make(project, "Done.", batches=[["stop using tabs"]])
    report = await agent.run("go", model=MODEL)
    assert report.status != "stopped" and len(gateway.requests) == 1
    assert any(item.metadata.get("typed") == "stop using tabs" for item in agent.messages)


async def test_a_question_during_a_tool_call_is_answered_without_tools(project):
    agent, gateway, _events = make(
        project,
        call("read_file", path="cart.py"),
        "Because I wanted to check it.",
        "Done.",
        batches=[[], ["why did you read it?"]],
    )
    await agent.run("go", model=MODEL)
    answering = gateway.requests[1]
    assert answering.tools == []  # The answer can only be words.
    assert answering.messages[-1].content.endswith(
        "why did you read it?"
    )  # Last, after the result.
    roles = [item.role.value for item in agent.messages]
    assert roles == ["user", "assistant", "tool", "user", "assistant", "user", "assistant"]
    assert agent.messages[4].content == "Because I wanted to check it."
    assert agent.messages[3].metadata["typed"] == "why did you read it?"


async def test_two_questions_typed_together_are_answered_one_after_the_other(project):
    agent, gateway, _events = make(
        project,
        call("list_files"),
        "First answer.",
        "Second answer.",
        "Done.",
        batches=[[], ["why?", "and why not tests?"]],
    )
    await agent.run("go", model=MODEL)
    answers = [item.content for item in agent.messages if item.role is MessageRole.ASSISTANT]
    assert answers == ["", "First answer.", "Second answer.", "Done."]
    assert [item.content for item in agent.messages if item.role is MessageRole.USER][1:3] == [
        "why?",
        "and why not tests?",
    ]
    assert all(request.tools == [] for request in gateway.requests[1:3])


async def test_a_question_that_fails_goes_into_the_request_as_words(project):
    agent, _gateway, _events = make(
        project,
        call("list_files"),
        RuntimeError("the model is down"),
        "Done.",
        batches=[[], ["why?"]],
    )
    report = await agent.run("go", model=MODEL)
    assert report.status == "done"  # The work goes on; nothing is lost.
    assert [item.role.value for item in agent.messages][3:5] == ["user", "assistant"]
    assert agent.messages[3].content == "why?" and agent.messages[4].content == "Done."


async def test_a_silent_model_does_not_answer_a_question_and_the_words_go_on(project):
    agent, gateway, _events = make(project, call("list_files"), "", "Done.", batches=[[], ["why?"]])
    await agent.run("go", model=MODEL)
    where = next(i for i, item in enumerate(agent.messages) if item.metadata.get("typed") == "why?")
    assert agent.messages[where + 1].content == "Done."  # No empty answer was put in its place.
    assert len(gateway.requests) == 3


async def test_questions_during_work_are_capped_per_turn(project, monkeypatch):
    monkeypatch.setattr(engine, "TALK_MAX_QUESTIONS", 1)
    agent, gateway, _events = make(
        project,
        call("list_files"),
        "First answer.",
        "Done.",
        batches=[[], ["why?", "and why not tests?"]],
    )
    await agent.run("go", model=MODEL)
    assert len(gateway.requests) == 3  # One answer, then the work; the second is words.
    assert any(item.metadata.get("typed") == "and why not tests?" for item in agent.messages)


async def test_unattended_work_takes_questions_as_words_as_it_always_did(project):
    agent, gateway, _events = make(project, "Done.", batches=[["why?"]])
    await agent.run("go", model=MODEL, mode=engine.UNATTENDED)
    assert len(gateway.requests) == 1  # No answer is asked for: the words are in the request.
    assert gateway.requests[0].tools != []


async def test_a_helper_run_takes_questions_as_words_as_it_always_did(project):
    agent, gateway, _events = make(project, "Done.", batches=[["why?"]])
    agent.depth = 1  # A helper that another agent started: no answer is asked for meanwhile.
    await agent.run("go", model=MODEL)
    assert len(gateway.requests) == 1
    assert any(item.metadata.get("typed") == "why?" for item in agent.messages)


async def test_words_typed_with_a_stop_word_are_kept_in_the_conversation(project):
    agent, gateway, _events = make(project, "never asked", batches=[["add tests", "enough"]])
    report = await agent.run("go", model=MODEL)
    assert report.status == "stopped" and gateway.requests == []
    assert agent.messages[-1].metadata.get("typed") == "add tests"


async def test_a_call_written_as_text_in_an_answer_is_not_shown_as_the_answer(project):
    written = 'TOOL {"name": "read_file", "arguments": {"path": "cart.py"}}'
    agent, _gateway, _events = make(
        project, call("list_files"), written, "Done.", batches=[[], ["why?"]]
    )
    await agent.run("go", model=MODEL)
    where = next(i for i, item in enumerate(agent.messages) if item.metadata.get("typed") == "why?")
    assert agent.messages[where + 1].content == "Done."  # The words went into the request instead.
    assert all(
        "TOOL" not in item.content for item in agent.messages if item.role is MessageRole.ASSISTANT
    )
