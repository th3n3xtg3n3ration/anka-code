# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Helpers with their own conversations, and going back in one."""

import asyncio

import pytest

from tests.scripted import MODEL, ScriptedGateway, call
from tests.unit.test_agent import make, project  # noqa: F401

RESEARCH = call("research", questions=["Where is total?", "Which tests exist?"])


class ByConversation(ScriptedGateway):
    """The agent follows the script; each helper follows its own."""

    def __init__(self, *replies, helper):
        super().__init__(*replies)
        self.helper = helper
        self.helpers = []

    async def execute_request(self, request):
        first = request.messages[0].content
        if "helper of another agent" not in first:
            return await super().execute_request(request)
        self.helpers.append(request)
        own = ScriptedGateway(await self.helper(first, len(request.messages)), cost_usd=0.1)
        return await own.execute_request(request)


async def test_helpers_answer_side_by_side(project):  # noqa: F811
    together = asyncio.Event()
    waiting = []

    async def helper(first, count):
        if count > 1:
            return "In cart.py:1." if "total?" in first else "One test."
        waiting.append(first)
        if len(waiting) == 2:
            together.set()
        await asyncio.wait_for(together.wait(), 5)  # Both work at the same time.
        return call("read_file", path="cart.py")

    agent, _gateway, events = make(project)
    agent.gateway = gateway = ByConversation(RESEARCH, "Done.", helper=helper)
    report = await agent.run("explain", model=MODEL)
    [result] = gateway.results()
    assert "Question 1: Where is total?\nIn cart.py:1." in result and "One test." in result
    # What they read stays with them, what they cost does not.
    assert "return 0" not in result and len(agent.messages) == 4
    assert report.usage.requests == 6 and report.usage.cost_usd == pytest.approx(0.4)
    tools = {spec["name"] for spec in gateway.helpers[0].tools}
    assert tools == {"list_files", "read_file", "search", "code_map"}
    assert not events.asked and len(agent.sessions.list_sessions()) == 1


async def test_a_helper_that_fails_or_oversteps_does_not_stop_the_others(project):  # noqa: F811
    async def helper(first, count):
        if "total?" in first:
            return RuntimeError("busy")
        if count == 1:
            return call("write_file", path="made.txt", content="x")
        return "Fine."

    agent, _gateway, _events = make(project)
    agent.gateway = gateway = ByConversation(RESEARCH, "Done.", helper=helper)
    await agent.run("explain", model=MODEL, mode="auto")
    [result] = gateway.results()
    assert "(failed: busy)" in result and "Fine." in result
    assert not (project / "made.txt").exists()


async def test_questions_are_limited(project):  # noqa: F811
    agent, gateway, _events = make(
        project, call("research", questions=["a"] * 5), call("research", questions=[]), "Done."
    )
    await agent.run("explain", model=MODEL)
    assert all("one to 4" in text for text in gateway.results())


async def test_stopping_the_agent_stops_its_helpers(project):  # noqa: F811
    stopped = []

    async def helper(_first, _count):
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            stopped.append(True)
            raise

    agent, _gateway, _events = make(project)
    agent.gateway = gateway = ByConversation(RESEARCH, helper=helper)
    task = asyncio.ensure_future(agent.run("explain", model=MODEL))
    while len(gateway.helpers) < 2:
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert stopped == [True, True]


# Going back ---------------------------------------------------------------


def write(name, content):
    return call("write_file", path=name, content=content)


async def three_requests(project):  # noqa: F811
    cart = call("edit_file", path="cart.py", old_text="return 0", new_text="return 1")
    agent, _gateway, events = make(
        project,
        *[write("a.txt", "one"), "First.", [call("read_file", path="cart.py"), cart], "Second."],
        *[
            call("edit_file", path="cart.py", old_text="return 1", new_text="return 2"),
            "Third.",
            "Again.",
        ],
    )
    for request in ("first", "second", "third"):
        await agent.run(request, model=MODEL, mode="auto")
    assert "return 2" in (project / "cart.py").read_text(encoding="utf-8")
    return agent


async def test_going_back_restores_files_and_conversation(project):  # noqa: F811
    agent = await three_requests(project)
    point = agent.rewind(1, files=True)
    assert point.request == "second" and point.changed == ["cart.py"]
    assert "return 0" in (project / "cart.py").read_text(encoding="utf-8")
    assert (project / "a.txt").exists()
    assert [item.content for item in agent.messages][-1] == "First."
    assert [turn.user_prompt for turn in agent.sessions.get_or_create_session().turns] == ["first"]
    await agent.run("fourth", model=MODEL)
    assert [item.request for item in agent.points] == ["first", "fourth"]


async def test_the_conversation_alone_can_go_back(project):  # noqa: F811
    agent = await three_requests(project)
    agent.rewind(0, files=False)
    assert agent.messages == [] and (project / "a.txt").exists()


async def test_nothing_is_restored_over_the_users_own_edits(project):  # noqa: F811
    agent = await three_requests(project)
    (project / "a.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(RuntimeError, match="a.txt was changed"):
        agent.rewind(0, files=True)
    assert "return 2" in (project / "cart.py").read_text(encoding="utf-8")
    assert len(agent.points) == 3 and len(agent.messages) > 3


async def test_what_was_undone_before_is_no_obstacle(project):  # noqa: F811
    agent = await three_requests(project)
    agent.checkpoints.undo()
    agent.rewind(0, files=True)
    assert "return 0" in (project / "cart.py").read_text(encoding="utf-8")
    assert not (project / "a.txt").exists()


async def test_there_is_no_way_back_behind_a_summary(project):  # noqa: F811
    agent = await three_requests(project)
    agent.gateway.replies = ["Summary."]
    await agent.compact(MODEL)
    assert agent.points == []
