# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A summary of what is before a request: the request on and what follows it stay; undo brings all back."""

import pytest

from anka.agent.engine import Agent, RewindPoint
from anka.agent.events import AgentEvents
from anka.protocols.messages import AnkaMessage, MessageRole
from tests.scripted import MODEL, ScriptedGateway

USER, ASSISTANT, TOOL = MessageRole.USER, MessageRole.ASSISTANT, MessageRole.TOOL


def two_requests(tmp_path):
    agent = Agent(ScriptedGateway("The first part was about cart.py."), tmp_path, AgentEvents())
    agent.messages = [
        AnkaMessage(USER, "Add a total to cart.py"),
        AnkaMessage(ASSISTANT, "I will read it first."),
        AnkaMessage(TOOL, "x" * 300, {"name": "read_file"}),
        AnkaMessage(ASSISTANT, "The total is in cart.py now."),
        AnkaMessage(USER, "Also keep the tests green"),
        AnkaMessage(ASSISTANT, "The tests are green."),
    ]
    first = RewindPoint("Add a total to cart.py", 0, 1, "cp-1", [])
    second = RewindPoint("Also keep the tests green", 4, 2, "cp-2", [])
    agent.points = [first, second]
    return agent, first, second


async def test_the_request_on_and_what_follows_stay_word_for_word(tmp_path):
    agent, first, second = two_requests(tmp_path)
    kept = agent.messages[4:]
    await agent.compact(MODEL, before_at=4)
    assert agent.messages[0].metadata.get("summary") is True
    assert "The first part was about cart.py." in agent.messages[0].content
    assert agent.messages[1:] == kept


async def test_the_points_on_and_after_the_summary_keep_their_place(tmp_path):
    agent, first, second = two_requests(tmp_path)
    await agent.compact(MODEL, before_at=4)
    assert [point.request for point in agent.points] == ["Also keep the tests green"]
    assert agent.points[0].messages == 1  # Now right after the summary.


async def test_undo_brings_back_the_whole_conversation_and_its_points(tmp_path):
    agent, first, second = two_requests(tmp_path)
    original = list(agent.messages)
    await agent.compact(MODEL, before_at=4)
    agent.unsummarize()
    assert agent.messages == original
    assert [(point.request, point.messages) for point in agent.points] == [
        ("Add a total to cart.py", 0),
        ("Also keep the tests green", 4),
    ]


async def test_requests_made_after_the_summary_survive_the_undo(tmp_path):
    agent, first, second = two_requests(tmp_path)
    original = list(agent.messages)
    await agent.compact(MODEL, before_at=4)
    agent.messages.append(AnkaMessage(USER, "Now add a test"))
    later = RewindPoint("Now add a test", 3, 3, "cp-3", [])
    agent.points.append(later)
    agent.unsummarize()
    assert agent.messages == [*original, AnkaMessage(USER, "Now add a test")]
    assert later.messages == 6


async def test_the_first_request_has_nothing_before_it(tmp_path):
    agent, first, second = two_requests(tmp_path)
    with pytest.raises(RuntimeError):
        await agent.compact(MODEL, before_at=0)


async def test_a_reopened_conversation_can_be_summarized_before_an_answer(tmp_path):
    """After a restart the requests have no rewind points; the messages are enough to find them."""
    agent, first, second = two_requests(tmp_path)
    agent.points = []
    await agent.compact(MODEL, before_at=4)
    assert agent.messages[0].metadata.get("summary") is True
    assert agent.messages[1].content == "Also keep the tests green"


async def test_a_summary_before_a_message_that_is_not_a_request_is_refused(tmp_path):
    agent, first, second = two_requests(tmp_path)
    with pytest.raises(RuntimeError):
        await agent.compact(MODEL, before_at=3)  # An answer, not a request.
    with pytest.raises(RuntimeError):
        await agent.compact(MODEL, before_at=0)  # Nothing before the first.


async def test_a_point_already_summarized_is_refused(tmp_path):
    agent, first, second = two_requests(tmp_path)
    await agent.compact(MODEL, before_at=4)
    with pytest.raises(RuntimeError):
        await agent.compact(MODEL, before_at=4)


async def test_the_undo_survives_a_restart(tmp_path):
    agent, first, second = two_requests(tmp_path)
    original = list(agent.messages)
    await agent.compact(MODEL, before_at=4)
    saved = agent.sessions.load_compactions(agent.sessions.get_or_create_session().session_id)
    assert saved[-1]["after"] == 1 + 2  # The summary and the two messages that stayed.
    assert saved[-1]["kept"] == 0
    assert original[0].content == "Add a total to cart.py"


async def test_a_request_taken_back_after_the_summary_does_not_return_with_the_undo(tmp_path):
    agent, first, second = two_requests(tmp_path)
    original = list(agent.messages)
    await agent.compact(MODEL, before_at=4)
    assert [point.request for point in agent.rewind_points()] == [first.request, second.request]
    agent.rewind(1, files=False)
    agent.unsummarize()
    assert agent.messages == original[:4]
    assert [point.request for point in agent.points] == [first.request]
