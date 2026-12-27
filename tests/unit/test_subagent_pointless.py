# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Sub-agents: a task already given in this request, or the whole request before any look, is refused."""

from anka.conversation.tools import ToolError
from anka.protocols.messages import MessageRole
from tests.scripted import MODEL, call
from tests.unit.test_agent import make, project  # noqa: F401


def tool_results(request):
    return [item.content for item in request.messages if item.role is MessageRole.TOOL]


async def test_the_same_task_twice_in_one_request_is_refused_with_what_to_do(project):  # noqa: F811
    first = call("delegate", tasks=[{"task": "look at cart.py", "mode": "read"}])
    again = call("delegate", tasks=[{"task": "  Look at  CART.py ", "mode": "read"}])
    agent, gateway, _events = make(project, first, "sub answer", again, "final")
    report = await agent.run("check the cart", model=MODEL)
    assert report.status == "done" and report.text == "final"
    refused = tool_results(gateway.requests[3])[-1]
    assert "already had this task in this request" in refused and "Use its answer" in refused


async def test_the_same_task_in_another_request_is_allowed(project):  # noqa: F811
    task = call("delegate", tasks=[{"task": "look at cart.py", "mode": "read"}])
    agent, gateway, _events = make(project, task, "one", "done one", task, "two", "done two")
    await agent.run("check the cart", model=MODEL)
    report = await agent.run("check the cart again", model=MODEL)
    assert report.text == "done two"
    assert not any("already had" in text for text in tool_results(gateway.requests[-2]))


async def test_the_whole_request_before_any_look_is_refused(project):  # noqa: F811
    whole = call("delegate", tasks=[{"task": "check the cart", "mode": "read"}])
    look = call("read_file", path="cart.py")
    agent, gateway, _events = make(project, whole, look, whole, "sub answer", "final")
    report = await agent.run("check the cart", model=MODEL)
    assert report.status == "done" and report.text == "final"
    refused = tool_results(gateway.requests[1])[-1]
    assert "This task is the whole request" in refused and "first look yourself" in refused
    # After a look, the same handover is no longer refused: the agent has done something itself.
    assert "already" not in " ".join(tool_results(gateway.requests[3]))


async def test_a_part_of_the_request_is_not_refused(project):  # noqa: F811
    part = call("delegate", tasks=[{"task": "list the functions in cart.py", "mode": "read"}])
    agent, gateway, _events = make(project, part, "sub answer", "final")
    report = await agent.run("check the cart", model=MODEL)
    assert report.text == "final"
    assert "whole request" not in " ".join(tool_results(gateway.requests[1]))


async def test_an_empty_task_is_refused(project):  # noqa: F811
    from anka.agent.delegation import parse_tasks

    try:
        parse_tasks({"tasks": [{"task": "  ", "mode": "read"}]}, {})
    except ToolError as exc:
        assert "must not be empty" in str(exc)
    else:
        raise AssertionError("an empty task was accepted")
