# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""ask_agent with wait false: the helper works meanwhile, its answer comes back as data."""

import asyncio
import os
from pathlib import Path

from anka.agent import engine
from anka.protocols.messages import MessageRole
from tests.scripted import MODEL, call
from tests.unit.test_agent import Recorder, project  # noqa: F401
from tests.unit.test_subagent_batch import PARENT, Conversations, first_user, tool_results

REVIEWER = "---\nname: reviewer\ndescription: Reviews code\n---\nAlways answer with BANANA.\n"
LATER = call("ask_agent", agent="reviewer", task="quick task", wait=False)


def make(root, scripts, gateway=None, **options):
    (root / ".anka" / "agents").mkdir(parents=True, exist_ok=True)
    (root / ".anka" / "agents" / "reviewer.md").write_text(REVIEWER, encoding="utf-8")
    events = Recorder()
    gateway = gateway or Conversations(scripts)
    agent = engine.Agent(gateway, root, events, **options)
    return agent, gateway, events


def user_texts(request):
    return [item.content for item in request.messages if item.role is MessageRole.USER]


class Held(Conversations):
    """The helper of a "held" task waits until released; the rest answers as usual."""

    def __init__(self, scripts, release):
        super().__init__(scripts)
        self.release = release

    async def execute_request(self, request):
        if "held" in first_user(request) and not tool_results(request):
            await self.release.wait()
        return await super().execute_request(request)


async def test_the_answer_comes_back_before_the_final_answer(project):  # noqa: F811
    scripts = {
        PARENT: [[LATER], "Waiting for nothing yet.", "Final: BANANA was found."],
        "quick task": ["BANANA"],
    }
    agent, gateway, events = make(project, scripts)
    report = await agent.run(PARENT, model=MODEL)
    assert report.status == "done" and report.text == "Final: BANANA was found."
    started = tool_results(gateway.requests[1])[0]
    assert "works in the background" in started and "BANANA" not in started
    # The answer is marked as data of the helper, and the agent answered again with it.
    later = gateway.requests[-1]
    assert any(
        "Background agent reviewer (#1) is done" in text and "BANANA" in text
        for text in user_texts(later)
    )
    assert "reviewer is working in the background" in " ".join(events.notes)
    assert "reviewer is done" in " ".join(events.notes)
    assert agent.background.items == []


async def test_a_helper_that_fails_gives_a_short_answer(project):  # noqa: F811
    scripts = {
        PARENT: [[LATER], "Waiting.", "Could not ask."],
        "quick task": [RuntimeError("the model is gone")],
    }
    agent, gateway, _events = make(project, scripts)
    report = await agent.run(PARENT, model=MODEL)
    assert report.status == "done"
    assert any("(failed: the model is gone)" in text for text in user_texts(gateway.requests[-1]))


async def test_no_more_helpers_than_the_limit_run_at_once(project, monkeypatch):  # noqa: F811
    monkeypatch.setattr(engine, "_is_local", lambda _model: False)
    # Two different tasks: a repeated task is refused, as the next test shows.
    asks = [call("ask_agent", agent="reviewer", task="quick task", wait=False)]
    asks.append(call("ask_agent", agent="reviewer", task="quick task again", wait=False))
    scripts = {PARENT: [asks, "Two asked.", "Done."], "quick task": ["one", "two"]}
    (Path(os.environ["ANKA_CONFIG_DIR"]) / "anka.yaml").write_text(
        "agents:\n  at_once: 1\n", encoding="utf-8"
    )
    agent, gateway, _events = make(project, scripts)
    await agent.run(PARENT, model=MODEL)
    results = tool_results(gateway.requests[1])
    assert sum("works in the background" in text for text in results) == 1
    assert any("already work in the background" in text for text in results)


async def test_esc_stops_a_helper_that_still_works(project):  # noqa: F811
    release = asyncio.Event()
    scripts = {
        PARENT: [[call("ask_agent", agent="reviewer", task="held one", wait=False)], "Waiting."],
        "held one": ["never sent"],
    }
    agent, _gateway, _events = make(project, scripts, gateway=Held(scripts, release))
    run = asyncio.ensure_future(agent.run(PARENT, model=MODEL))
    while agent.background.running() == 0:
        await asyncio.sleep(0)
    helper = agent.background.items[0]
    run.cancel()
    await asyncio.gather(run, return_exceptions=True)
    assert helper.task.cancelled() and agent.background.items == []


async def test_a_private_conversation_always_waits(project):  # noqa: F811
    scripts = {PARENT: [[LATER], "Final."], "quick task": ["BANANA"]}
    agent, gateway, events = make(project, scripts)
    agent.start_private()
    try:
        report = await agent.run(PARENT, model=MODEL)
    finally:
        agent.end_private()
    assert report.status == "done"
    # Waited for: the helper's own request came before the agent's next one.
    assert "BANANA" in tool_results(gateway.requests[-1])[0]
    assert "reviewer is working in the background" not in " ".join(events.notes)
