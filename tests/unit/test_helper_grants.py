# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A named helper's file may name tools and MCP servers: only what the parent has now, never more."""

from dataclasses import dataclass, field
from pathlib import Path

from anka.agent.specialists import SPECIALIST_TOOLS, Specialist, _names, find_specialists, grant
from anka.agent.subagents import READ_TOOLS
from anka.agent.tools import Toolbox
from tests.scripted import MODEL, call
from tests.unit.test_agent import Recorder, project  # noqa: F401
from tests.unit.test_subagent_batch import PARENT, first_user, make_agent


def spec(**fields):
    base = dict(name="reviewer", description="Reviews", instructions="Review.", path=Path("x"))
    base.update(fields)
    return Specialist(**base)


def test_a_file_gets_only_the_tools_the_parent_has_and_the_helper_allows():
    item = spec(tools=("read_file", "run_command", "edit_file"))
    # The parent lacks run_command, and edit_file is not a tool a helper ever gets.
    tools, servers, missing = grant(item, ["read_file", "search"], [])
    assert tools == ("read_file",)
    assert servers == ()
    assert missing == ["run_command", "edit_file"]


def test_a_file_without_tools_gets_the_default_set_the_parent_has():
    tools, _servers, missing = grant(spec(), SPECIALIST_TOOLS, [])
    assert tools == SPECIALIST_TOOLS and missing == []
    tools, _servers, _missing = grant(spec(), ["read_file"], [])
    assert tools == ("read_file",)  # Never more than the parent has now.


def test_a_read_sub_agent_keeps_its_own_ceiling():
    tools, _servers, missing = grant(spec(tools=("run_command",)), READ_TOOLS, [], READ_TOOLS)
    assert tools == () and missing == ["run_command"]


def test_servers_are_granted_only_when_the_parent_has_them():
    tools, servers, missing = grant(spec(servers=("docs", "payments")), SPECIALIST_TOOLS, ["docs"])
    assert servers == ("docs",)
    assert missing == ["payments"]


def test_names_from_a_list_or_a_comma_text_and_odd_values_are_left_out():
    assert _names("Read_File, search") == ("read_file", "search")
    assert _names(["read_file", 3, None, "bad name!", "x" * 81, "read_file"]) == ("read_file",)
    assert _names(None) == () and _names(42) == ()


def test_the_file_reads_its_tools_and_servers(tmp_path):
    folder = tmp_path / ".anka" / "agents"
    folder.mkdir(parents=True)
    (folder / "reviewer.md").write_text(
        "---\nname: reviewer\ndescription: Reviews\ntools: read_file, search\n"
        "servers: docs\n---\nReview.\n",
        encoding="utf-8",
    )
    item = find_specialists(tmp_path)["reviewer"]
    assert item.tools == ("read_file", "search") and item.servers == ("docs",)


@dataclass
class FakeTool:
    server: str
    name: str
    spec: dict = field(default_factory=dict)


class FakeHub:
    def __init__(self, tools, servers):
        self.listed = {tool.name: tool for tool in tools}
        self.servers = [type("Server", (), {"name": name})() for name in servers]


def test_a_helper_sees_the_tools_of_its_granted_servers_only(project):  # noqa: F811
    tools = [
        FakeTool(
            "docs", "docs_search", {"name": "docs_search", "description": "d", "parameters": {}}
        ),
        FakeTool("pay", "pay_refund", {"name": "pay_refund", "description": "d", "parameters": {}}),
    ]
    toolbox = Toolbox(project, Recorder(), mcp=FakeHub(tools, ["docs", "pay"]))
    toolbox.only = ("read_file",)
    names = {spec["name"] for spec in toolbox.catalog}
    assert "docs_search" not in names and "pay_refund" not in names
    toolbox.helper_servers = frozenset({"docs"})
    names = {spec["name"] for spec in toolbox.catalog}
    assert "docs_search" in names and "pay_refund" not in names


async def test_a_sub_agent_gets_the_granted_tools_and_no_more(project):  # noqa: F811
    folder = project / ".anka" / "agents"
    folder.mkdir(parents=True)
    (folder / "reviewer.md").write_text(
        "---\nname: reviewer\ndescription: Reviews code\ntools: read_file, run_command\n---\n"
        "Say BANANA.\n",
        encoding="utf-8",
    )
    scripts = {
        PARENT: [
            [call("delegate", tasks=[{"task": "task check", "mode": "read", "agent": "reviewer"}])],
            "ok",
        ],
        "task check": ["BANANA"],
    }
    agent, gateway, events = make_agent(project, scripts)
    await agent.run(PARENT, model=MODEL)
    sub_request = next(r for r in gateway.requests if "task check" in first_user(r))
    names = {tool["name"] for tool in sub_request.tools}
    assert names <= {"read_file"}  # run_command is in the file, but read sub-agents never get it.
    assert "run_command" not in names
    assert any("run_command" in note and "not here" in note for note in events.notes)


async def test_a_missing_server_is_said_once_per_session(project):  # noqa: F811
    folder = project / ".anka" / "agents"
    folder.mkdir(parents=True)
    (folder / "reviewer.md").write_text(
        "---\nname: reviewer\ndescription: Reviews code\nservers: payments\n---\nSay BANANA.\n",
        encoding="utf-8",
    )
    scripts = {
        PARENT: [
            [call("delegate", tasks=[{"task": "task one", "mode": "read", "agent": "reviewer"}])],
            [call("delegate", tasks=[{"task": "task two", "mode": "read", "agent": "reviewer"}])],
            "ok",
        ],
        "task one": ["BANANA"],
        "task two": ["BANANA"],
    }
    agent, _gateway, events = make_agent(project, scripts)
    await agent.run(PARENT, model=MODEL)
    said = [note for note in events.notes if "payments" in note]
    assert len(said) == 1 and "which is not here" in said[0]
