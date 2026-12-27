# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A background helper stops alone; ask_agent refuses a task the request already gave."""

import asyncio

import pytest

from anka.agent import engine
from anka.protocols.messages import MessageRole
from tests.scripted import MODEL, call
from tests.unit.test_agent import Recorder, project  # noqa: F401
from tests.unit.test_subagent_batch import Conversations, first_user, tool_results

REVIEWER = "---\nname: reviewer\ndescription: Reviews code\n---\nSay BANANA.\n"
PARENT = "wait for the reviewer"


class Stuck(Conversations):
    """The helper of a task that starts with "held" answers only when it is stopped."""

    async def execute_request(self, request):
        if "held" in first_user(request) and not tool_results(request):
            await asyncio.Event().wait()
        return await super().execute_request(request)


def make(root, scripts, gateway=None):
    (root / ".anka" / "agents").mkdir(parents=True, exist_ok=True)
    (root / ".anka" / "agents" / "reviewer.md").write_text(REVIEWER, encoding="utf-8")
    gateway = gateway or Conversations(scripts)
    return engine.Agent(gateway, root, Recorder()), gateway


async def test_one_background_helper_stops_alone_and_the_model_is_told(project):  # noqa: F811
    scripts = {
        PARENT: [
            [call("ask_agent", agent="reviewer", task="held task", wait=False)],
            None,  # Filled in below: the user stops the helper while the agent goes on.
            "final",
        ],
        "held task": ["never"],
    }
    agent, gateway = make(project, scripts, Stuck(scripts))

    def stop_now(_request):  # Its answer comes back only after the stop, so it is not waited for.
        assert agent.stop_background("reviewer") == "Stopped background helper reviewer."
        return "still waiting"

    scripts[PARENT][1] = stop_now
    report = await agent.run(PARENT, model=MODEL)
    assert report.status == "done" and report.text == "final"
    seen = " ".join(
        m.content for r in gateway.requests for m in r.messages if m.role is MessageRole.USER
    )
    assert "(stopped by the user)" in seen
    assert "The user stopped the background helper reviewer" in seen


async def test_stopping_a_helper_that_is_not_running_says_so(project):  # noqa: F811
    agent, _gateway = make(project, {})
    with pytest.raises(LookupError):
        agent.stop_background("reviewer")


async def test_ask_agent_refuses_the_same_task_twice_in_one_request(project):  # noqa: F811
    scripts = {
        PARENT: [
            [call("ask_agent", agent="reviewer", task="one part of it")],
            [call("ask_agent", agent="reviewer", task="  ONE part of it ")],
            "final",
        ],
        "one part of it": ["BANANA"],
    }
    agent, gateway = make(project, scripts)
    report = await agent.run(PARENT, model=MODEL)
    assert report.text == "final"
    refused = tool_results(gateway.requests[3])[-1]
    assert "already given to a helper in this request" in refused


async def test_the_same_task_in_another_request_is_allowed_for_ask_agent(project):  # noqa: F811
    scripts = {
        PARENT: [
            [call("ask_agent", agent="reviewer", task="one part of it")],
            "first done",
            [call("ask_agent", agent="reviewer", task="one part of it")],
            "second done",
        ],
        "one part of it": ["BANANA", "BANANA"],
    }
    agent, _gateway = make(project, scripts)
    await agent.run(PARENT, model=MODEL)
    report = await agent.run(PARENT, model=MODEL)
    assert report.text == "second done"


async def test_a_budget_does_not_break_ask_agent(project):  # noqa: F811
    scripts = {
        PARENT: [[call("ask_agent", agent="reviewer", task="one part")], "final"],
        "one part": ["BANANA"],
    }
    agent, gateway = make(project, scripts)
    agent.max_budget_usd = 5.0  # The budget is split over the agents that are asked.
    report = await agent.run(PARENT, model=MODEL)
    assert report.text == "final"
