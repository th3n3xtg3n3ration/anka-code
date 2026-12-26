# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/btw: a side question that uses the conversation, no tools, and is not kept."""

import asyncio

import pytest

from anka.agent.engine import ASIDE_NOTE
from anka.gateway import TaskUsage
from tests.scripted import ScriptedGateway
from tests.unit.test_console import console_shell  # noqa: F401


def test_btw_answers_without_tools_and_keeps_nothing(console_shell):  # noqa: F811
    gateway = ScriptedGateway("It is 4.")
    console_shell.agent.gateway = gateway
    before = list(console_shell.agent.messages)
    turns = len(console_shell.agent.sessions.get_or_create_session().turns)
    text = console_shell.run("/btw what is 2+2")
    assert "It is 4." in text
    request = gateway.requests[0]
    assert request.tools == []
    assert ASIDE_NOTE in request.system_prompt
    assert request.messages[-1].content == "what is 2+2"
    assert console_shell.agent.messages == before
    assert len(console_shell.agent.sessions.get_or_create_session().turns) == turns


def test_btw_counts_its_tokens_in_the_session(console_shell):  # noqa: F811
    console_shell.agent.gateway = ScriptedGateway("Yes.")
    console_shell.run("/btw is it?")
    assert console_shell.state.tokens == 15


def test_btw_needs_a_question(console_shell):  # noqa: F811
    console_shell.agent.gateway = ScriptedGateway()
    with pytest.raises(RuntimeError, match="/btw <question>"):
        console_shell.run("/btw")
    assert console_shell.agent.gateway.requests == []


def test_btw_is_one_request_capped_by_max_tokens(console_shell):  # noqa: F811
    gateway = ScriptedGateway("short")
    console_shell.agent.gateway = gateway
    asyncio.run(console_shell.agent.aside("why", "m", TaskUsage()))
    assert len(gateway.requests) == 1
    assert gateway.requests[0].max_tokens == 2_048


def test_btw_includes_the_conversation(console_shell):  # noqa: F811
    agent = console_shell.agent
    agent.messages = []
    gateway = ScriptedGateway("ok")
    agent.gateway = gateway
    asyncio.run(agent.aside("hi", "m", TaskUsage()))
    assert [message.content for message in gateway.requests[0].messages] == ["hi"]
