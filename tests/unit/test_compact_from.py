# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A summary from a chosen request on: what is before it stays word for word, and undo brings all back."""

from types import SimpleNamespace

import pytest

from anka.agent.engine import Agent, RewindPoint
from anka.agent.events import AgentEvents
from anka.cli.shell import AnkaInteractiveShell
from anka.protocols.messages import AnkaMessage, MessageRole
from tests.scripted import MODEL, ScriptedGateway

USER, ASSISTANT, TOOL = MessageRole.USER, MessageRole.ASSISTANT, MessageRole.TOOL


def conversation():
    return [
        AnkaMessage(USER, "Add a total to cart.py"),
        AnkaMessage(ASSISTANT, "I will read it first."),
        AnkaMessage(TOOL, "x" * 3_000, {"name": "read_file"}),
        AnkaMessage(ASSISTANT, "The total is in cart.py now."),
        AnkaMessage(USER, "Also keep the tests green"),
    ]


def two_requests(tmp_path):
    agent = Agent(ScriptedGateway("The tests were kept green."), tmp_path, AgentEvents())
    agent.messages = conversation()
    first = RewindPoint("Add a total to cart.py", 0, 1, "cp-1", [])
    second = RewindPoint("Also keep the tests green", 4, 2, "cp-2", [])
    agent.points = [first, second]
    return agent, first, second


async def test_the_requests_before_the_point_stay_word_for_word(tmp_path):
    agent, first, second = two_requests(tmp_path)
    before = list(agent.messages[:4])
    await agent.compact(MODEL, start=second)
    assert agent.messages[:4] == before
    assert agent.messages[4].metadata.get("summary") is True
    assert "The tests were kept green." in agent.messages[4].content
    assert len(agent.messages) == 5


async def test_the_summary_covers_only_what_is_from_the_point_on(tmp_path):
    agent, first, second = two_requests(tmp_path)
    await agent.compact(MODEL, start=second)
    assert agent.messages[4].metadata["asked"] == ["Also keep the tests green"]
    assert agent.points == [first]  # The point before stays; the one summarized is in the summary.


async def test_undo_brings_back_the_whole_conversation(tmp_path):
    agent, first, second = two_requests(tmp_path)
    original = list(agent.messages)
    await agent.compact(MODEL, start=second)
    agent.unsummarize()
    assert agent.messages == original
    assert agent.points == [first, second]


async def test_requests_made_after_the_summary_survive_the_undo(tmp_path):
    agent, first, second = two_requests(tmp_path)
    original = list(agent.messages)
    await agent.compact(MODEL, start=second)
    agent.messages.append(AnkaMessage(USER, "Now add a test"))
    later = RewindPoint("Now add a test", 5, 3, "cp-3", [])
    agent.points.append(later)
    agent.unsummarize()
    assert agent.messages == [*original, AnkaMessage(USER, "Now add a test")]
    assert later.messages == 5


async def test_a_point_that_is_already_summarized_is_refused(tmp_path):
    agent, first, second = two_requests(tmp_path)
    await agent.compact(MODEL, start=second)
    with pytest.raises(RuntimeError):
        await agent.compact(MODEL, start=second)


async def test_a_plain_summary_still_covers_everything(tmp_path):
    agent, first, second = two_requests(tmp_path)
    await agent.compact(MODEL)
    assert len(agent.messages) == 1 and agent.points == []


class Screen:
    def __init__(self, choice):
        self.choice = choice

    async def choose_async(self, question, options):
        self.options = options
        return self.choice


async def test_the_menu_lists_the_requests_newest_first_and_returns_the_chosen_one(tmp_path):
    agent, first, second = two_requests(tmp_path)
    shell = SimpleNamespace(agent=agent, screen=Screen("1"))
    chosen = await AnkaInteractiveShell._pick_summary_start(shell)
    assert chosen is second
    assert [option.value for option in shell.screen.options] == ["1", "0"]


async def test_the_menu_cancelled_chooses_nothing(tmp_path):
    agent, first, second = two_requests(tmp_path)
    shell = SimpleNamespace(agent=agent, screen=Screen(""))
    assert await AnkaInteractiveShell._pick_summary_start(shell) is None
