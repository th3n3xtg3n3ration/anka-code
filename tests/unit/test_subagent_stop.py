# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/agents stop N: one running sub-agent stops, the others go on, nothing of it is kept."""

import asyncio

import pytest

from anka.agent import engine
from anka.protocols.messages import MessageRole
from tests.scripted import MODEL, call
from tests.unit.test_agent import Recorder, project  # noqa: F401
from tests.unit.test_subagent_batch import PARENT, Conversations, first_user, tool_results


class Held(Conversations):
    """A sub-agent whose task starts with "held" waits until it is stopped; the rest answer."""

    async def execute_request(self, request):
        if "held one" in first_user(request) and not tool_results(request):
            await asyncio.Event().wait()  # Only a stop ends it.
        return await super().execute_request(request)


async def wait_until(condition):
    """Let the loop run until the condition holds; it counts loop turns, not seconds."""
    for _ in range(10_000):
        if condition():
            return
        await asyncio.sleep(0)
    raise AssertionError("the condition never held")


async def test_one_sub_agent_stops_and_the_others_go_on(project):  # noqa: F811
    scripts = {
        PARENT: [
            [
                call(
                    "delegate",
                    tasks=[
                        {"task": "held one", "mode": "read"},
                        {"task": "task fast", "mode": "read"},
                    ],
                )
            ],
            "final",
        ],
        "task fast": ["fast answer"],
    }
    events = Recorder()
    gateway = Held(scripts)
    agent = engine.Agent(gateway, project, events)
    run = asyncio.ensure_future(agent.run(PARENT, model=MODEL))
    await wait_until(
        lambda: agent.subagents.items and agent.subagents.items[0].task_ref is not None
    )
    await wait_until(lambda: agent.subagents.items[1].status == "done")
    assert agent.stop_subagent(1) == "Stopped sub-agent 1."
    report = await run
    assert report.status == "done" and report.text == "final"
    statuses = {item.number: item.status for item in agent.subagents.items}
    assert statuses == {1: "stopped", 2: "done"}
    answers = " ".join(tool_results(gateway.requests[-1]))
    assert "stopped by the user" in answers and "fast answer" in answers
    assert "do not start it again" in answers
    # Providers refuse a message between a tool call and its result.
    messages = gateway.requests[-1].messages
    for before, after in zip(messages, messages[1:]):
        if getattr(before, "tool_calls", None):
            assert after.role is MessageRole.TOOL
    assert any(getattr(message, "tool_calls", None) for message in messages)


async def test_stopping_a_number_that_is_not_running_says_so(project):  # noqa: F811
    agent = engine.Agent(Conversations({}), project, Recorder())
    with pytest.raises(LookupError):
        agent.stop_subagent(3)


def test_the_stop_refuses_a_sub_agent_that_is_done(project):  # noqa: F811
    from anka.agent.subagents import SubAgentLedger

    ledger = SubAgentLedger()
    item = ledger.start("read", "look")
    with pytest.raises(LookupError):
        ledger.stop(item.number)  # Not running yet: it has no task to stop.
