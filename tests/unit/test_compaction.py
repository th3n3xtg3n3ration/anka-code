# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Summaries: an empty or absurdly short answer is never kept; what is left is still whole."""

import json

import pytest

from anka.agent import engine
from anka.agent.engine import Agent, RewindPoint, TurnReport
from anka.agent.events import AgentEvents
from anka.conversation.session import SessionManager
from anka.protocols.messages import AnkaMessage, MessageRole
from tests.scripted import MODEL, ScriptedGateway
from tests.unit.test_agent import GOOD_EDIT, YES, Recorder, make, project  # noqa: F401

USER, ASSISTANT, TOOL = MessageRole.USER, MessageRole.ASSISTANT, MessageRole.TOOL


def conversation(result="x" * 30_000):
    return [
        AnkaMessage(USER, "Add a total to cart.py"),
        AnkaMessage(ASSISTANT, "I will read it first."),
        AnkaMessage(TOOL, result, {"name": "read_file"}),
        AnkaMessage(ASSISTANT, "The total is in cart.py now."),
        AnkaMessage(USER, "Also keep the tests green"),
    ]


async def test_an_empty_summary_is_never_kept(tmp_path):
    gateway = ScriptedGateway("", "", "")
    agent = Agent(gateway, tmp_path, Recorder(answers=[]))
    agent.messages = conversation()
    await agent.compact(MODEL)
    text = agent.messages[0].content
    assert "Add a total to cart.py" in text and "Also keep the tests green" in text
    assert len(gateway.requests) == 3  # Whole, shorter, and only the words: then no model.


async def test_a_failed_summary_is_tried_with_a_shorter_transcript(tmp_path):
    gateway = ScriptedGateway("", "The total was added to cart.py.")
    agent = Agent(gateway, tmp_path, Recorder(answers=[]))
    agent.messages = conversation()
    await agent.compact(MODEL)
    first, second = gateway.requests
    assert len(second.prompt) < len(first.prompt)
    assert "[Summary of the conversation so far]\nThe total was added to cart.py." in (
        agent.messages[0].content
    )


async def test_a_summary_far_too_short_for_its_transcript_is_refused(tmp_path):
    gateway = ScriptedGateway("Ok.", "The total was added to cart.py, and the tests pass.")
    agent = Agent(gateway, tmp_path, Recorder(answers=[]))
    agent.messages = conversation()
    await agent.compact(MODEL)
    assert "the tests pass" in agent.messages[0].content and "Ok." not in agent.messages[0].content


async def test_without_a_model_the_summary_keeps_requests_plan_files_and_tests(tmp_path):
    gateway = ScriptedGateway("", "", "")
    agent = Agent(gateway, tmp_path, Recorder(answers=[]))
    agent.messages = conversation()
    agent.messages.insert(
        1,
        AnkaMessage(
            ASSISTANT,
            "Plan: read cart.py, then add sum().",
            {"tool_calls": [{"id": "a", "name": "read_file", "arguments": {}}]},
        ),
    )
    agent.messages.append(AnkaMessage(TOOL, "3 passed, 0 failed", {"name": "run_command"}))
    agent.points = [RewindPoint("Add a total to cart.py", 0, 0, "cp-1", ["cart.py"])]
    await agent.compact(MODEL)
    text = agent.messages[0].content
    assert "Add a total to cart.py" in text and "Also keep the tests green" in text
    assert "Plan: read cart.py, then add sum()." in text
    assert "cart.py" in text and "3 passed, 0 failed" in text


def test_the_answer_follows_the_window():
    assert engine.summary_tokens(8_000) == 1_000
    assert engine.summary_tokens(32_000) == 4_000
    assert engine.summary_tokens(1_000_000) == 8_192


async def test_without_any_answer_the_conversation_stays_as_it_is(tmp_path):
    class Down(ScriptedGateway):
        async def execute_request(self, request):
            raise RuntimeError("no connection")

    agent = Agent(Down(), tmp_path, AgentEvents())
    agent.messages = conversation()
    with pytest.raises(RuntimeError, match="no connection"):
        await agent.compact(MODEL)
    assert len(agent.messages) == 5


async def test_a_second_summary_takes_over_the_requests_once(tmp_path):
    first, second = "First summary. " * 50, "Second summary. " * 50
    agent = Agent(ScriptedGateway(first, second), tmp_path, AgentEvents())
    agent.messages = conversation()
    await agent.compact(MODEL)
    agent.messages.append(AnkaMessage(USER, "Now add a test"))
    await agent.compact(MODEL)
    text = agent.messages[0].content
    assert "First summary" not in text and "Second summary" in text
    listed = text.split(engine.SUMMARY_HEAD)[0].strip().splitlines()[1:]
    assert listed == ["- Add a total to cart.py", "- Also keep the tests green", "- Now add a test"]


# The conversation before a summary is kept, and /rewind and undo can reach it ---------------


async def test_the_conversation_before_a_summary_is_kept_on_disk(tmp_path):
    gateway = ScriptedGateway("A summary.")
    agent = Agent(gateway, tmp_path, Recorder(answers=[]))
    agent.messages = conversation()
    await agent.compact(MODEL)
    session_id = agent.sessions.get_or_create_session().session_id
    kept = agent.sessions.load_compactions(session_id)
    assert kept[0]["messages"][0]["content"] == "Add a total to cart.py"
    assert len(agent.sessions.get_or_create_session().messages) == 1
    resumed = Agent(ScriptedGateway(), tmp_path, Recorder(answers=[]))
    resumed.resume(session_id)
    assert len(resumed.compactions) == 1
    assert resumed.compactions[0].messages[-1].content == "Also keep the tests green"


async def test_undo_the_summary_brings_back_the_whole_conversation_and_keeps_what_came_after(
    tmp_path,
):
    gateway = ScriptedGateway("A summary.")
    agent = Agent(gateway, tmp_path, Recorder(answers=[]))
    agent.messages = conversation()
    await agent.compact(MODEL)
    agent.messages.append(AnkaMessage(MessageRole.USER, "And one more thing"))
    agent.unsummarize()
    texts = [item.content for item in agent.messages]
    assert texts[0] == "Add a total to cart.py" and texts[-1] == "And one more thing"
    assert not any("[Summary of the conversation" in text for text in texts)
    assert agent.compactions == [] and agent._full_again


def test_undo_without_a_summary_says_so(tmp_path):
    agent = Agent(ScriptedGateway(), tmp_path, Recorder(answers=[]))
    with pytest.raises(RuntimeError, match="no summary"):
        agent.unsummarize()


async def test_rewind_reaches_the_requests_before_a_summary_and_their_files(project):  # noqa: F811
    replies = [GOOD_EDIT, "Fixed.", "A summary of the fix.", "Later."]
    agent, _gateway, _events = make(project, *replies, answers=[YES])
    await agent.run("fix it", model=MODEL)
    await agent.compact(MODEL)
    await agent.run("more", model=MODEL)
    assert [point.request for point in agent.rewind_points()] == ["fix it", "more"]
    agent.rewind(0, files=True)
    assert (project / "cart.py").read_text(encoding="utf-8").count("return 0") == 1
    assert agent.messages == [] and agent.compactions == []


async def test_a_summary_says_how_to_bring_the_conversation_back(tmp_path):
    gateway = ScriptedGateway("A summary.")
    events = Recorder(answers=[])
    agent = Agent(gateway, tmp_path, events)
    agent.messages = conversation()
    agent.gateway.window = 8_000
    await agent._compact_if_needed(MODEL, "more", TurnReport())
    assert any("undo the summary" in text for text in events.notes)


def test_removing_a_conversation_removes_what_was_kept_beside_it(tmp_path):
    manager = SessionManager(tmp_path)
    session = manager.get_or_create_session()
    manager.save_compactions(session.session_id, [{"messages": [], "points": []}])
    folder = manager.session_folder(session.session_id)
    assert (folder / "compactions.json").is_file()
    manager.remove(session.session_id)
    assert not folder.exists() and not (tmp_path / f"{session.session_id}.json").exists()


async def test_later_summaries_keep_the_requests_once(tmp_path):
    gateway = ScriptedGateway(
        "The first part of the work, summarized in a few lines of text. " * 5,
        "The second part, summarized in a few lines of text as well. " * 5,
    )
    agent = Agent(gateway, tmp_path, Recorder(answers=[]))
    agent.messages = conversation()
    await agent.compact(MODEL)
    agent.messages.append(AnkaMessage(USER, "Now the tests"))
    agent.messages.append(AnkaMessage(ASSISTANT, "Done."))
    await agent.compact(MODEL)
    text = agent.messages[0].content
    assert text.count("Add a total to cart.py") == 1 and text.count("Now the tests") == 1
    assert text.count("[The user's requests, word for word]") == 1


async def test_after_an_undo_the_full_conversation_stays_until_a_summary_really_happens(tmp_path):
    gateway = ScriptedGateway(
        "The first summary of the work, long enough to be kept as one."
        " It says what was asked, what was read and changed, which tests ran and what they said, and what is still open for the next step, in plain words that the agent can pick up again.",
        "The second summary of the work, long enough to be kept as one."
        " It says what was asked, what was read and changed, which tests ran and what they said, and what is still open for the next step, in plain words that the agent can pick up again.",
        window=20_000,
    )
    agent = Agent(gateway, tmp_path, Recorder(answers=[]))
    agent.messages = conversation()
    await agent.compact(MODEL)
    agent.unsummarize()
    overhead = len(json.dumps(agent.toolbox.specs, ensure_ascii=False)) // 4
    big = "x" * 4 * (16_000 - overhead)  # Between 0.7 and 0.9 of the window.
    agent.messages = [AnkaMessage(USER, big), AnkaMessage(ASSISTANT, "ok"), AnkaMessage(USER, "Go")]
    before = len(gateway.requests)
    await agent._compact_if_needed(MODEL, "more", TurnReport())
    await agent._compact_if_needed(MODEL, "more", TurnReport())
    assert len(gateway.requests) == before
    agent.messages.append(AnkaMessage(USER, "x" * 4 * 4_000))  # Past 0.9: a summary is needed.
    await agent._compact_if_needed(MODEL, "more", TurnReport())
    assert len(gateway.requests) == before + 1
    assert not agent._full_again


@pytest.mark.parametrize(
    "damage",
    [
        "{not json",
        '{"a": 1}',
        '[{"messages": [], "points": [{"request": "x"}]}]',
        '[{"messages": [{"role": "bogus", "content": "x"}], "points": []}]',
    ],
)
async def test_a_damaged_compactions_file_never_stops_a_resume(tmp_path, damage):
    agent = Agent(
        ScriptedGateway("A summary of the work so far, long enough to be kept as one. " * 4),
        tmp_path,
        Recorder(answers=[]),
    )
    agent.messages = conversation()
    await agent.compact(MODEL)
    session_id = agent.sessions.get_or_create_session().session_id
    folder = agent.sessions.session_folder(session_id)
    (folder / "compactions.json").write_text(damage, encoding="utf-8")
    resumed = Agent(ScriptedGateway(), tmp_path, Recorder(answers=[]))
    resumed.resume(session_id)
    assert resumed.compactions == []
    assert not (folder / "compactions.json").exists()
    assert any(item.name.startswith("compactions-damaged") for item in folder.iterdir())
