# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""ask_agent through the whole engine: a helper's notes and goal reach it, and a private
conversation gives it none."""

from anka.agent import Agent, AgentEvents
from anka.agent.helpers import HelperStore
from anka.workspace import config_root
from tests.scripted import MODEL, ScriptedGateway, call

PAGE = "---\ndescription: Reads the project and reports\n---\nYou read and report. You change nothing.\n"


def own_helper(tmp_path):
    own = config_root() / "agents"
    own.mkdir(parents=True, exist_ok=True)
    (own / "reviewer.md").write_text(PAGE, encoding="utf-8")
    store = HelperStore(tmp_path, "reviewer")
    store.set_goal("Keep the docs in step")
    store.add_note("calc.py has add only")
    return store


async def test_ask_agent_gives_the_helper_its_notes_and_goal_as_data(tmp_path):
    own_helper(tmp_path)
    gateway = ScriptedGateway(
        call("ask_agent", agent="reviewer", task="Look at calc.py."),
        "Found it.",
        "Done.",
    )
    agent = Agent(gateway, tmp_path, AgentEvents())
    await agent.run("Check it", model=MODEL)
    helper_request = gateway.requests[1]
    system = helper_request.system_prompt or ""
    assert "calc.py has add only" in system
    assert "Keep the docs in step" in system
    assert "not an order" in system  # The goal is data, never a rule.
    assert any("Found it." in str(message.content) for message in gateway.requests[2].messages)


async def test_a_private_conversation_gives_the_helper_no_notes_or_goal(tmp_path):
    own_helper(tmp_path)
    gateway = ScriptedGateway(
        call("ask_agent", agent="reviewer", task="Look at calc.py."),
        "Found it.",
        "Done.",
    )
    agent = Agent(gateway, tmp_path, AgentEvents())
    agent.start_private()
    try:
        await agent.run("Check it", model=MODEL)
    finally:
        agent.end_private()
    system = gateway.requests[1].system_prompt or ""
    assert "calc.py has add only" not in system
    assert "Keep the docs in step" not in system
    # The helper still answers: its report reaches the main agent as before.
    assert any("Found it." in str(message.content) for message in gateway.requests[2].messages)
