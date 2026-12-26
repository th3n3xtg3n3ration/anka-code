# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Many MCP servers' tools are found on demand, not sent with every request."""

import re
import sys
from pathlib import Path

import pytest

from anka.agent import AgentEvents, Decision, mcp_find
from anka.agent.mcp import McpHub, McpTool
from anka.agent.mcp_find import DEFER_ABOVE_TOKENS, FIND_TOOLS, deferred, tokens_of
from anka.agent.policy import USER, Policy, parse_rule
from anka.agent.tools import Toolbox, TurnContext
from tests.scripted import MODEL, call
from tests.unit.test_agent import make

SERVER = str(Path(__file__).parent.parent / "mcp_server.py")
LIST = "mcp__many__list_issues"
DELETE = "mcp__many__delete_issue"


def hub_of(root, *args):
    from anka.cli.config.manager import McpServerConfig

    servers = {"many": McpServerConfig(command=sys.executable, args=[SERVER, *args])}
    return McpHub(servers, root)


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project").mkdir()
    return tmp_path / "project"


@pytest.fixture
async def many(project):
    hub = hub_of(project, "many")
    assert await hub.start() == []
    yield hub
    await hub.close()


def names(specs):
    return [spec["name"] for spec in specs]


def mcp_names(box):
    return [name for name in names(box.specs) if name.startswith("mcp__")]


async def test_a_few_tools_are_sent_as_before(project):
    hub = hub_of(project)
    await hub.start()
    try:
        box = Toolbox(project, AgentEvents(), mcp=hub)
        assert not deferred(hub.specs) and tokens_of(hub.specs[0]) < DEFER_ABOVE_TOKENS
        assert mcp_names(box) == [spec["name"] for spec in hub.specs]
        assert FIND_TOOLS not in names(box.specs)
    finally:
        await hub.close()


async def test_many_tools_are_found_not_sent(many, project):
    box = Toolbox(project, AgentEvents(), mcp=many)
    assert deferred(many.specs)
    assert mcp_names(box) == []
    find = next(spec for spec in box.specs if spec["name"] == FIND_TOOLS)
    assert "many: list_issues, delete_issue, tool_00" in find["description"]
    assert len(find["description"]) < 2_000


async def test_the_list_of_tools_is_cut_and_says_how_many_are_left_out(many, project, monkeypatch):
    monkeypatch.setattr(mcp_find, "MAX_CATALOG_CHARS", 120)
    box = Toolbox(project, AgentEvents(), mcp=many)
    find = next(spec for spec in box.specs if spec["name"] == FIND_TOOLS)
    assert "many: list_issues, delete_issue, tool_00" in find["description"]
    assert "tool_39" not in find["description"]
    assert re.search(r"\.\.\. \d+ more, search", find["description"])


async def test_found_tools_are_sent_from_the_next_request_on(project, many):
    agent, gateway, events = make(
        project,
        call(FIND_TOOLS, query="list open issues"),
        call(LIST, project="web"),
        "Done.",
        answers=[Decision(True)],
        mcp=many,
    )
    await agent.run("what issues are open", model=MODEL)
    first, second, third = gateway.requests
    assert LIST not in [spec["name"] for spec in first.tools]
    assert LIST in [spec["name"] for spec in second.tools]
    # Approval is still asked for an MCP call, as it was before.
    assert [request.rule for request in events.asked] == ["mcp:many:list_issues"]
    assert "ran list_issues" in gateway.results()[1]
    assert LIST in [spec["name"] for spec in third.tools]


async def test_a_tool_that_was_not_offered_does_not_run(project, many):
    agent, gateway, events = make(
        project,
        call(LIST, project="web"),
        call(LIST, project="web"),
        "Done.",
        answers=[Decision(True)],
        mcp=many,
    )
    await agent.run("open issues", model=MODEL)
    refused, answered = gateway.results()
    assert "was not offered yet" in refused and '"name": "mcp__many__list_issues"' in refused
    assert "ran list_issues" not in refused and "ran list_issues" in answered
    assert len(events.asked) == 1


async def test_a_denied_tool_is_never_found_or_run(project, many):
    agent, gateway, events = make(
        project,
        call(FIND_TOOLS, query="delete issue"),
        call(DELETE, project="web"),
        "Done.",
        answers=[Decision(True)],
        mcp=many,
    )
    agent.toolbox.policy = Policy([parse_rule("mcp:many:delete_*", "deny", USER)])
    await agent.run("remove the issue", model=MODEL)
    found, refused = gateway.results()
    assert "delete_issue" not in found and "list_issues" in found
    assert "not allowed" in refused and not events.asked
    assert DELETE not in [spec["name"] for spec in gateway.requests[-1].tools]


async def test_planning_finds_only_tools_that_only_read(project, many):
    agent, gateway, _events = make(project, call(FIND_TOOLS, query="issue"), "Plan.", mcp=many)
    await agent.run("plan it", model=MODEL, mode="plan")
    found = gateway.results()[0]
    assert LIST in found and DELETE not in found


def test_a_new_conversation_starts_with_nothing_found(project, many):
    box = Toolbox(project, AgentEvents(), mcp=many)
    box._offered.append(LIST)
    assert LIST in names(box.specs)
    box.forget()
    assert LIST not in names(box.specs)


async def test_found_tools_keep_their_order_and_come_last(project, many):
    box = Toolbox(project, AgentEvents(), mcp=many)
    turn = TurnContext(mode="ask", checkpoint=None)
    await box._find_tools({"query": "tool 07"}, turn)
    await box._find_tools({"query": "list issues"}, turn)
    offered = [name for name in names(box.specs) if name.startswith("mcp__")]
    assert offered == box._offered
    assert offered[0] == "mcp__many__tool_07" and LIST in offered[1:]
    before = names(box.specs)
    await box._find_tools({"query": "tool 12"}, turn)
    after = names(box.specs)
    # What was sent before keeps its place; the tool found now comes last.
    assert after[: len(before)] == before and after[-1] == "mcp__many__tool_12"


async def test_an_unknown_query_says_what_to_do(project, many):
    box = Toolbox(project, AgentEvents(), mcp=many)
    turn = TurnContext(mode="ask", checkpoint=None)
    missing = await box._find_tools({"query": "zebra"}, turn)
    assert 'No tool matches "zebra"' in missing.content and "many (42 tools)" in missing.content
    empty = await box._find_tools({"query": " "}, turn)
    assert "Say in words what you need" in empty.content
    assert box._offered == []


def test_helpers_get_only_their_own_tools(project, many):
    box = Toolbox(project, AgentEvents(), mcp=many)
    box.only = ["read_file"]
    assert names(box.specs) == ["read_file"]


def test_words_match_in_the_plural_and_inside_joined_names():
    tools = [McpTool("tracker", name, "", {}) for name in ("createIssue", "list_users")]
    assert [tool.name for tool in mcp_find.search(tools, "issues")] == ["createIssue"]
    assert [tool.name for tool in mcp_find.search(tools, "user")] == ["list_users"]


def test_every_server_is_named_even_after_one_with_many_tools():
    tools = [McpTool("big", f"tool_number_{n}", "", {}) for n in range(200)]
    tools.append(McpTool("small", "search_mail", "", {}))
    text = mcp_find.find_spec(tools)["description"]
    assert "small: search_mail" in text and len(text) < 1_600
