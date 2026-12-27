# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A stronger model is asked only when the user named one, one question at a time, capped and paid for."""

import pytest

from anka.agent import Agent, AgentEvents, engine
from anka.agent.stronger import MAX_ASKS, STRONGER_SYSTEM
from anka.cli.config.manager import ModelRolesConfig
from anka.gateway import AIGateway
from anka.models.adapters.http import ProviderError
from anka.protocols.messages import AnkaMessage, MessageRole
from tests.scripted import MODEL, ScriptedGateway, call

STRONG = "big-one"
ASK = call("ask_stronger", question="Which design fits?")


def project(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    return tmp_path


def tool_names(request):
    return [spec["name"] for spec in request.tools or []]


async def run(gateway, tmp_path, budget=None):
    agent = Agent(gateway, project(tmp_path), AgentEvents(), max_budget_usd=budget)
    return await agent.run("Which design should I use?", model=MODEL, mode="write")


async def test_the_tool_is_offered_only_when_a_stronger_model_is_named(tmp_path):
    plain = ScriptedGateway("Fine.")
    await run(plain, tmp_path)
    assert "ask_stronger" not in tool_names(plain.requests[0])

    named = ScriptedGateway("Fine.", roles={"stronger": STRONG})
    await run(named, tmp_path)
    assert "ask_stronger" in tool_names(named.requests[0])


async def test_the_stronger_model_gets_only_the_question(tmp_path):
    gateway = ScriptedGateway(ASK, "Use the first one.", "Done.", roles={"stronger": STRONG})
    report = await run(gateway, tmp_path)
    asked = gateway.requests[1]
    assert asked.model_name == STRONG
    assert asked.prompt == "Which design fits?"
    assert asked.messages == []
    assert asked.system_prompt == STRONGER_SYSTEM
    assert report.asks == 1


async def test_the_price_of_the_answer_is_counted_in_the_task(tmp_path):
    gateway = ScriptedGateway(
        ASK, "Use the first one.", "Done.", roles={"stronger": STRONG}, cost_usd=0.5
    )
    report = await run(gateway, tmp_path)
    assert len(gateway.requests) == 3
    assert report.usage.cost_usd == pytest.approx(1.5)


async def test_a_request_asks_at_most_the_limit_and_the_rest_is_refused(tmp_path):
    many = [ASK] * (MAX_ASKS + 1)
    gateway = ScriptedGateway(
        many, *[f"answer {n}" for n in range(MAX_ASKS)], "Done.", roles={"stronger": STRONG}
    )
    await run(gateway, tmp_path)
    asked = [request for request in gateway.requests if request.model_name == STRONG]
    assert len(asked) == MAX_ASKS
    assert any(f"asked {MAX_ASKS} times" in result for result in gateway.results())


async def test_a_stronger_model_that_fails_is_an_answer_not_a_crash(tmp_path):
    gateway = ScriptedGateway(
        ASK, ProviderError("provider is away"), "Done.", roles={"stronger": STRONG}
    )
    report = await run(gateway, tmp_path)
    assert report.text == "Done."
    assert any("did not answer" in result for result in gateway.results())


async def test_the_stronger_model_is_not_asked_once_the_task_budget_is_used_up(tmp_path):
    gateway = ScriptedGateway(ASK, "Done.", roles={"stronger": STRONG}, cost_usd=0.05)
    # The task's own budget stops it at the next request, as always.
    with pytest.raises(RuntimeError, match="budget"):
        await run(gateway, tmp_path, budget=0.04)
    assert all(request.model_name != STRONG for request in gateway.requests)


def test_an_answer_of_the_stronger_model_is_never_left_out_of_a_later_request():
    answer = AnkaMessage(
        role=MessageRole.TOOL, content="x" * 500_000, metadata={"name": "ask_stronger"}
    )
    assert engine._can_be_left_out(answer) is False


def test_the_setting_is_read_and_a_real_gateway_checks_the_model_name():
    assert ModelRolesConfig(stronger=STRONG).stronger == STRONG
    assert ModelRolesConfig().stronger == ""
    gateway = AIGateway(credential_manager=None)
    gateway.role_settings = {"stronger": "no-such-model"}
    with pytest.raises(RuntimeError, match="stronger"):
        gateway.role_model("stronger")


async def test_an_empty_question_is_sent_back_and_nothing_is_asked(tmp_path):
    gateway = ScriptedGateway(
        call("ask_stronger", question="  "), "Done.", roles={"stronger": STRONG}
    )
    await run(gateway, tmp_path)
    assert all(request.model_name != STRONG for request in gateway.requests)
    assert any("send the question in full" in result for result in gateway.results())
