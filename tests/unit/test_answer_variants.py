# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Answers kept in place: the others are never sent to the model, moving between them keeps the chat."""

import pytest

from anka.agent.engine import Agent
from anka.agent.events import AgentEvents
from anka.cli import answers
from anka.conversation.session import ConversationTurn
from anka.protocols.messages import AnkaMessage, MessageRole
from tests.scripted import ScriptedGateway

USER, ASSISTANT, TOOL = MessageRole.USER, MessageRole.ASSISTANT, MessageRole.TOOL


def test_moving_right_and_left_keeps_every_answer_once():
    chosen, others = answers.rotate("A", ["B", "C"], 1)
    assert (chosen, others) == ("B", ["C", "A"])
    assert answers.rotate(chosen, others, -1) == ("A", ["B", "C"])
    assert answers.rotate("A", [], 1) == ("A", [])


def agent_with_exchange(tmp_path, answer="First answer."):
    agent = Agent(ScriptedGateway(), tmp_path, AgentEvents())
    agent.messages = [
        AnkaMessage(USER, "Explain the cache."),
        AnkaMessage(ASSISTANT, answer),
    ]
    session = agent.sessions.get_or_create_session()
    session.add_turn(ConversationTurn("t1", "Explain the cache.", answer))
    agent.sessions.save_session(session)
    return agent


def test_retry_drops_only_the_plain_last_exchange(tmp_path):
    agent = agent_with_exchange(tmp_path)
    assert agent.drop_last_exchange() is True
    assert agent.messages == []


def test_an_exchange_with_tool_calls_is_not_dropped(tmp_path):
    agent = agent_with_exchange(tmp_path)
    agent.messages[1].metadata["tool_calls"] = [{"id": "a", "name": "read_file", "arguments": {}}]
    agent.messages.append(
        AnkaMessage(TOOL, "file text", {"tool_call_id": "a", "name": "read_file"})
    )
    assert agent.drop_last_exchange() is False
    assert len(agent.messages) == 3


def test_the_chosen_answer_replaces_the_one_in_the_conversation(tmp_path):
    agent = agent_with_exchange(tmp_path)
    assert agent.replace_last_answer("Second answer.") is True
    assert agent.messages[-1].content == "Second answer."
    session = agent.sessions.get_or_create_session()
    assert session.turns[-1].assistant_response == "Second answer."


def test_kept_answers_are_never_part_of_what_the_model_sees(tmp_path):
    agent = agent_with_exchange(tmp_path)
    session = agent.sessions.get_or_create_session()
    session.turns[-1].variants = ["An answer that must not be sent."]
    agent.sessions.save_session(session)
    agent.replace_last_answer("Second answer.")
    assert all("must not be sent" not in item.content for item in agent.messages)


def test_the_kept_answers_are_saved_with_their_turn(tmp_path):
    agent = agent_with_exchange(tmp_path)
    session = agent.sessions.get_or_create_session()
    session.turns[-1].variants = ["Other answer."]
    agent.sessions.save_session(session)
    again = agent.sessions.resume(session.session_id)
    assert again.turns[-1].variants == ["Other answer."]


def test_an_answer_with_tools_cannot_be_swapped(tmp_path):
    agent = agent_with_exchange(tmp_path)
    agent.messages[1].metadata["tool_calls"] = [{"id": "a", "name": "x", "arguments": {}}]
    assert agent.replace_last_answer("Other.") is False
    assert agent.messages[1].content == "First answer."


@pytest.mark.parametrize("step", [1, -1, 3])
def test_any_step_keeps_the_set_of_answers(step):
    chosen, others = answers.rotate("A", ["B", "C"], step)
    assert sorted([chosen, *others]) == ["A", "B", "C"]


def test_an_answer_that_asked_for_a_tool_is_not_dropped_even_without_its_result(tmp_path):
    agent = agent_with_exchange(tmp_path)
    agent.messages[1].metadata["tool_calls"] = [{"id": "a", "name": "read_file", "arguments": {}}]
    assert agent.drop_last_exchange() is False
    assert len(agent.messages) == 2


def test_left_or_right_shows_the_chosen_answer_itself(tmp_path):
    from io import StringIO
    from types import SimpleNamespace

    from rich.console import Console

    from anka.cli.shell import AnkaInteractiveShell

    turn = ConversationTurn("t1", "q", "First answer text.", variants=["Second answer text."])
    session = SimpleNamespace(turns=[turn])
    out = StringIO()
    shell = SimpleNamespace(
        agent=SimpleNamespace(
            sessions=SimpleNamespace(get_or_create_session=lambda: session),
            replace_last_answer=lambda text: True,
        ),
        view=SimpleNamespace(last_answer=""),
        console=Console(file=out, width=80, color_system=None),
    )
    assert AnkaInteractiveShell._move_answer(shell, 1) is True
    assert "Second answer text." in out.getvalue()
    assert shell.view.last_answer == "Second answer text."
