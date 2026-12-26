# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Sub-agents: depth, count, read and write modes, the parent's rules, truncation, /agents."""

import asyncio
import io

from rich.console import Console

from anka.agent import AgentEvents, engine
from anka.agent.policy import USER, Policy, parse_rule
from anka.agent.subagents import MAX_REPORT_CHARS, MAX_SUBAGENTS_PER_TURN, SubAgent
from anka.cli.shell import AnkaInteractiveShell
from anka.conversation.tools import ToolError
from anka.protocols.messages import MessageRole
from tests.scripted import MODEL, ScriptedGateway, call
from tests.unit.test_agent import make, project  # noqa: F401

DELEGATE = call("delegate", task="look at cart.py", mode="read")


def tool_results(request):
    return [item.content for item in request.messages if item.role is MessageRole.TOOL]


async def test_sub_agent_cannot_start_another(project):  # noqa: F811
    agent, gateway, _events = make(project, DELEGATE, "sub asked", "final")
    # The sub-agent is offered no delegate tool; a direct try is refused too.
    sub = engine.Agent(gateway, project)
    sub.depth = 1
    try:
        await sub._delegate("again", "read", MODEL, engine.TurnReport())
    except ToolError as exc:
        assert "cannot start another sub-agent" in str(exc)
    else:
        raise AssertionError("a sub-agent started another one")
    report = await agent.run("look", model=MODEL)
    assert report.status == "done"


async def test_depth_one_sub_agent_has_no_delegate_tool(project):  # noqa: F811
    agent, gateway, _events = make(
        project,
        DELEGATE,
        call("delegate", task="nested", mode="read"),
        "nothing more",
        "final",
    )
    report = await agent.run("look", model=MODEL)
    assert report.status == "done"
    # The sub-agent's own request: its tool list has no delegate, so the call is unknown.
    sub_results = tool_results(gateway.requests[2])
    assert any("unknown tool 'delegate'" in text for text in sub_results)


async def test_count_limit_per_request(project):  # noqa: F811
    calls = [
        call("delegate", task=f"task {n}", mode="read") for n in range(MAX_SUBAGENTS_PER_TURN + 1)
    ]
    replies = [calls, *["answer"] * MAX_SUBAGENTS_PER_TURN, "final"]
    agent, gateway, _events = make(project, *replies)
    report = await agent.run("look", model=MODEL)
    assert report.status == "done"
    results = tool_results(gateway.requests[-1])
    assert any(f"the limit is {MAX_SUBAGENTS_PER_TURN} sub-agents" in text for text in results)
    # One request for the parent, one per sub-agent, one for the parent's last answer.
    assert len(gateway.requests) == 1 + MAX_SUBAGENTS_PER_TURN + 1
    assert len(agent.subagents.items) == MAX_SUBAGENTS_PER_TURN


async def test_read_mode_cannot_write(project):  # noqa: F811
    before = (project / "cart.py").read_text(encoding="utf-8")
    agent, gateway, _events = make(
        project,
        DELEGATE,
        call("write_file", path="cart.py", content="changed\n"),
        "I could not write.",
        "final",
    )
    await agent.run("look", model=MODEL)
    assert any("unknown tool 'write_file'" in text for text in tool_results(gateway.requests[2]))
    assert (project / "cart.py").read_text(encoding="utf-8") == before


async def test_write_mode_works_on_a_copy(project):  # noqa: F811
    agent, gateway, events = make(
        project,
        [call("delegate", task="fix total", mode="write")],
        [call("read_file", path="cart.py")],
        [call("edit_file", path="cart.py", old_text="return 0", new_text="return sum(items)")],
        "Changed it in the copy.",
        "final",
    )
    report = await agent.run("fix it", model=MODEL)
    assert report.status == "done"
    # The project is untouched, and nothing was asked of the user.
    assert "return 0" in (project / "cart.py").read_text(encoding="utf-8")
    assert report.changed == [] and events.asked == []
    result = tool_results(gateway.requests[-1])[0]
    assert "It changed 1 file(s) in its copy: cart.py" in result
    assert "NOTHING was applied" in result
    assert "+    return sum(items)" in result
    assert agent.subagents.items[0].changed == ["cart.py"]
    assert agent.subagents.items[0].status == "done"
    # The copy lives in a folder of its own, so the project's files are the same as before.
    assert sorted(path.name for path in project.iterdir() if path.name != ".git") == [
        "cart.py",
        "tests",
    ]


async def test_parent_rules_are_respected(project):  # noqa: F811
    policy = Policy([parse_rule("edit:cart.py", "deny", USER)])
    agent, gateway, _events = make(
        project,
        [call("delegate", task="fix total", mode="write")],
        [call("read_file", path="cart.py")],
        [call("edit_file", path="cart.py", old_text="return 0", new_text="return 1")],
        "Could not edit.",
        "final",
        policy=policy,
    )
    await agent.run("fix it", model=MODEL)
    assert any("not allowed" in text for text in tool_results(gateway.requests[3]))
    result = tool_results(gateway.requests[-1])[0]
    assert "It changed no files." in result
    assert "return 0" in (project / "cart.py").read_text(encoding="utf-8")


async def test_long_answers_are_truncated(project):  # noqa: F811
    agent, gateway, _events = make(project, DELEGATE, "x" * (MAX_REPORT_CHARS * 3), "final")
    await agent.run("look", model=MODEL)
    result = tool_results(gateway.requests[-1])[0]
    assert "characters left out" in result
    assert len(result) < MAX_REPORT_CHARS + 300


async def test_agents_lists_sub_agents_of_the_session(project):  # noqa: F811
    agent, _gateway, _events = make(project)
    agent.subagents.items = [
        SubAgent(1, "read", "find where totals are summed", "done"),
        SubAgent(2, "write", "fix the total", "timed out", ["cart.py"]),
    ]
    buffer = io.StringIO()
    shell = AnkaInteractiveShell.__new__(AnkaInteractiveShell)
    shell.agent = agent
    shell.console = Console(file=buffer, width=120, color_system=None)
    shell._show_subagents()
    text = buffer.getvalue()
    assert "#1" in text and "find where totals are summed" in text
    assert "#2" in text and "timed out" in text and "[cart.py]" in text


async def test_agents_without_sub_agents_says_so(project):  # noqa: F811
    agent, _gateway, _events = make(project)
    buffer = io.StringIO()
    shell = AnkaInteractiveShell.__new__(AnkaInteractiveShell)
    shell.agent = agent
    shell.console = Console(file=buffer, width=120, color_system=None)
    shell._show_subagents()
    assert "No sub-agents in this session yet" in buffer.getvalue()


def test_new_conversation_forgets_sub_agents(project):  # noqa: F811
    agent, _gateway, _events = make(project)
    agent.subagents.items = [SubAgent(1, "read", "x")]
    agent.new_conversation()
    assert agent.subagents.items == []


class SlowGateway(ScriptedGateway):
    """The first request is quick; a sub-agent's requests take longer than its time."""

    async def execute_request(self, request):
        if self.requests:
            await asyncio.sleep(5)
        return await super().execute_request(request)


async def test_sub_agent_has_a_time_cap(project, monkeypatch):  # noqa: F811
    monkeypatch.setattr(engine, "SUBAGENT_SECONDS", 0.05)
    gateway = SlowGateway(DELEGATE, "too late", "final")
    agent = engine.Agent(gateway, project, AgentEvents())
    report = await agent.run("look", model=MODEL)
    assert report.status == "done"
    assert agent.subagents.items[0].status == "timed out"
    assert "(timed out)" in tool_results(gateway.requests[-1])[0]
