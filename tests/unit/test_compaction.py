"""Summaries: an empty or absurdly short answer is never kept; what is left is still whole."""

import pytest

from anka.agent import engine
from anka.agent.engine import Agent, RewindPoint
from anka.agent.events import AgentEvents
from anka.protocols.messages import AnkaMessage, MessageRole
from tests.scripted import MODEL, ScriptedGateway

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
    agent = Agent(gateway, tmp_path, AgentEvents())
    agent.messages = conversation()
    await agent.compact(MODEL)
    text = agent.messages[0].content
    assert "Add a total to cart.py" in text and "Also keep the tests green" in text
    assert len(gateway.requests) == 3  # Whole, shorter, and only the words: then no model.


async def test_a_failed_summary_is_tried_with_a_shorter_transcript(tmp_path):
    gateway = ScriptedGateway("", "The total was added to cart.py.")
    agent = Agent(gateway, tmp_path, AgentEvents())
    agent.messages = conversation()
    await agent.compact(MODEL)
    first, second = gateway.requests
    assert len(second.prompt) < len(first.prompt)
    assert "[Summary of the conversation so far]\nThe total was added to cart.py." in (
        agent.messages[0].content
    )


async def test_a_summary_far_too_short_for_its_transcript_is_refused(tmp_path):
    gateway = ScriptedGateway("Ok.", "The total was added to cart.py, and the tests pass.")
    agent = Agent(gateway, tmp_path, AgentEvents())
    agent.messages = conversation()
    await agent.compact(MODEL)
    assert "the tests pass" in agent.messages[0].content and "Ok." not in agent.messages[0].content


async def test_without_a_model_the_summary_keeps_requests_plan_files_and_tests(tmp_path):
    gateway = ScriptedGateway("", "", "")
    agent = Agent(gateway, tmp_path, AgentEvents())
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
