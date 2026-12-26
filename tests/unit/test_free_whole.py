# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The real gateway and the real agent together, with stand-in providers: work never stops."""

import time

from anka.agent.engine import Agent
from anka.gateway import GatewayResponse, router
from anka.models.adapters.http import ProviderError
from anka.protocols.messages import AnkaMessage, MessageRole
from tests.unit.test_agent import Recorder
from tests.unit.test_free_sources import scripted_gateway

GEMINI, OLDER = "free/gemini/gemini-3.8-flash", "free/gemini/gemini-3.6-flash"


def used_up(minutes):
    """What a provider answers when the day's requests are gone until ``minutes`` from now."""
    return ProviderError(
        "Provider HTTP 429: free-models-per-day limit exceeded",
        status=429,
        retryable=False,
        reset_at=time.time() + minutes * 60,
    )


def agent_with(gateway, folder):
    events = Recorder(answers=[])
    agent = Agent(gateway, folder, events)
    waited = []

    async def pause(seconds):
        waited.append(seconds)
        gateway._slow_until.clear()  # The first source is back.

    agent.pause = pause
    return agent, waited


async def test_a_task_moves_on_to_the_next_source_in_the_same_conversation(monkeypatch, tmp_path):
    plan = {router.FREE_MODEL: [used_up(60)]}
    gateway, seen, _events = scripted_gateway(
        monkeypatch, plan, openrouter_api_key="o", gemini_api_key="g", anthropic_api_key="paid"
    )
    agent, waited = agent_with(gateway, tmp_path)
    report = await agent.run("what is this?", model=router.FREE_MODEL)
    assert (report.status, report.text) == ("done", "ok")
    assert seen == [router.FREE_MODEL, GEMINI] and not waited


async def test_a_task_waits_when_all_rest_and_goes_on_by_itself(monkeypatch, tmp_path):
    plan = {router.FREE_MODEL: [used_up(60)], GEMINI: [used_up(90)], OLDER: [used_up(90)]}
    gateway, seen, _events = scripted_gateway(
        monkeypatch, plan, openrouter_api_key="o", gemini_api_key="g", anthropic_api_key="paid"
    )
    agent, waited = agent_with(gateway, tmp_path)
    report = await agent.run("what is this?", model=router.FREE_MODEL)
    assert (report.status, report.text) == ("done", "ok")
    assert len(waited) == 1 and 3_500 < waited[0] <= 3_600
    assert not any("claude" in model for model in seen)


async def test_a_summary_waits_too_instead_of_ending_the_task(monkeypatch, tmp_path):
    plan = {router.FREE_MODEL: [used_up(60)], GEMINI: [used_up(90)], OLDER: [used_up(90)]}
    gateway, _seen, _events = scripted_gateway(
        monkeypatch, plan, openrouter_api_key="o", gemini_api_key="g"
    )
    answer = gateway._invoke_model_adapter

    async def long_answer(request, credentials):
        await answer(request, credentials)
        return GatewayResponse(text="The work so far. " * 30, model_name=request.model_name)

    gateway._invoke_model_adapter = long_answer
    agent, waited = agent_with(gateway, tmp_path)
    agent.messages = [
        AnkaMessage(MessageRole.USER, "Add a total"),
        AnkaMessage(MessageRole.ASSISTANT, "Done."),
    ]
    await agent.compact(router.FREE_MODEL)
    assert waited and "The work so far." in agent.messages[0].content


async def test_the_second_model_of_a_source_still_has_its_own_requests(monkeypatch, tmp_path):
    plan = {GEMINI: [used_up(90)]}
    keys = dict(gemini_api_key="g")
    gateway, seen, _events = scripted_gateway(monkeypatch, plan, **keys)
    agent, waited = agent_with(gateway, tmp_path)
    assert (await agent.run("what is this?", model=router.FREE_MODEL)).text == "ok"
    assert seen == [GEMINI, OLDER] and not waited
    # The next start knows which of the two is used up.
    later, seen, _events = scripted_gateway(monkeypatch, {}, **keys)
    assert await agent_with(later, tmp_path)[0].run("again", model=router.FREE_MODEL)
    assert seen == [OLDER]
