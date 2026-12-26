# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""MCP for unattended runs, pictures, tool filters, approvals, list changes, roots, timeouts."""

import asyncio
import json
import sys
from io import StringIO
from pathlib import Path

import pytest
from pydantic import ValidationError
from rich.console import Console

from anka.agent import Decision
from anka.agent.mcp import McpError, McpHub, McpServer
from anka.agent.policy import USER, Policy, parse_rule
from anka.agent.tools import UNATTENDED
from anka.cli.config import ConfigManager
from anka.cli.config.manager import McpServerConfig
from anka.execution.autonomous import AutonomousExecutor, TaskOutcome
from tests.scripted import MODEL, ScriptedGateway, call
from tests.unit.test_agent import make

SERVER = str(Path(__file__).parent.parent / "completion_server.py")


def config(*args, **options):
    return McpServerConfig(command=sys.executable, args=[SERVER, *args], **options)


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project").mkdir()
    return tmp_path / "project"


def pictures_in(agent):
    """The pictures that were put into the conversation, by message."""
    return [m.metadata["images"] for m in agent.messages if m.metadata.get("images")]


async def talk(project, *replies, hub, answers=(), mode="ask", policy=None):
    options = {"mcp": hub}
    if policy is not None:
        options["policy"] = policy
    agent, gateway, events = make(project, *replies, answers=answers, **options)
    try:
        report = await agent.run("go", model=MODEL, mode=mode)
    finally:
        await hub.close()
    return agent, gateway, events, report


# Tool lists ---------------------------------------------------------------


async def test_only_and_except_decide_which_tools_are_offered(tmp_path):
    hub = McpHub({"demo": config(tools={"only": ["alpha", "beta"], "except": ["beta"]})}, tmp_path)
    assert await hub.start() == []
    assert [spec["name"] for spec in hub.specs] == ["mcp__demo__alpha"]
    await hub.close()


async def test_a_list_change_is_listed_again(tmp_path):
    hub = McpHub({"demo": config()}, tmp_path)
    await hub.start()
    assert "mcp__demo__late" not in [spec["name"] for spec in hub.specs]
    assert (await hub.call("mcp__demo__add", {})).text == "added"
    for _ in range(100):
        if "mcp__demo__late" in [spec["name"] for spec in hub.specs]:
            break
        await asyncio.sleep(0.02)
    assert (await hub.call("mcp__demo__late", {})).text == "late ok"
    await hub.close()


async def test_roots_answer_the_project_folder(tmp_path):
    hub = McpHub({"demo": config()}, tmp_path)
    await hub.start()
    answer = json.loads((await hub.call("mcp__demo__roots", {})).text)
    await hub.close()
    assert answer["roots"] == [{"uri": tmp_path.as_uri(), "name": tmp_path.name}]


async def test_start_and_call_timeouts_are_the_users_to_set(tmp_path):
    hub = McpHub({"slow": config("slow-start", start_seconds=0.5)}, tmp_path)
    assert await hub.start() == ["slow: no answer within 0.5s"]
    await hub.close()
    hub = McpHub({"demo": config(call_seconds=0.5)}, tmp_path)
    await hub.start()
    with pytest.raises(McpError, match="did not answer within 0.5s"):
        await hub.call("mcp__demo__hang", {})
    await hub.close()


async def test_a_server_that_keeps_handing_back_a_cursor_is_stopped(tmp_path):
    hub = McpHub({"endless": config("endless")}, tmp_path)
    assert await asyncio.wait_for(hub.start(), 10) == []
    assert hub.specs == []
    await hub.close()


async def test_relists_never_overlap_and_a_change_during_one_gets_one_more(tmp_path):
    server = McpServer("demo", config(), tmp_path)
    calls, active, peak = [], 0, 0

    async def listing():
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        calls.append(1)
        if len(calls) == 1:
            server._relist_soon()  # A change arrives while the first listing runs.
        await asyncio.sleep(0.05)
        active -= 1
        return []

    server._list_tools = listing
    for _ in range(5):  # A burst before the listing starts is covered by that listing.
        server._relist_soon()
    while server._tasks:
        await asyncio.sleep(0.01)
    assert len(calls) == 2 and peak == 1


async def test_a_disabled_server_named_for_unattended_runs_is_reported(project):
    executor = AutonomousExecutor(
        root_path=project,
        console=Console(file=StringIO(), color_system=None),
        gateway=ScriptedGateway(),
    )
    executor.mcp_configs = {"off": config(enabled=False)}
    executor.mcp_names = ["off"]
    outcome = TaskOutcome(status="failed")
    hub = executor._mcp_hub(outcome, project)
    assert hub.servers == [] and outcome.mcp_problems == ["MCP server off is switched off"]
    await hub.close()


def test_a_misspelt_tool_setting_or_approval_is_refused():
    with pytest.raises(ValidationError):
        McpServerConfig(command="x", tools={"onyl": ["a"]})
    with pytest.raises(ValidationError):
        McpServerConfig(command="x", approve="always")


# Pictures -----------------------------------------------------------------


async def test_a_picture_reaches_the_model_as_a_user_picture(project):
    hub = McpHub({"demo": config(approve="read-only")}, project)
    agent, gateway, _events, _report = await talk(
        project, call("mcp__demo__picture"), "Seen.", hub=hub
    )
    assert "look" in gateway.results()[0]
    (sent,) = pictures_in(agent)
    assert [(p["media_type"], p["name"]) for p in sent] == [("image/png", "demo picture 1")]
    assert sent[0]["data"].startswith("iVBOR")


async def test_pictures_are_limited_and_bad_ones_are_left_out(project):
    hub = McpHub({"demo": config(approve="read-only")}, project)
    agent, gateway, _events, _report = await talk(
        project,
        call("mcp__demo__pictures"),
        call("mcp__demo__bad_picture"),
        "Seen.",
        hub=hub,
    )
    many, bad = gateway.results()[:2]
    assert len(pictures_in(agent)[0]) == 3
    assert many.count("[image left out]") == 2
    assert "[image left out]" in bad and "broken" in bad


# Approval in the console ----------------------------------------------------


async def test_approve_read_only_lets_reading_tools_run_without_a_question(project):
    hub = McpHub({"demo": config(approve="read-only")}, project)
    _agent, gateway, events, _report = await talk(
        project,
        call("mcp__demo__read"),
        call("mcp__demo__write"),
        "Done.",
        hub=hub,
        answers=[Decision(True)],
    )
    assert [request.rule for request in events.asked] == ["mcp:demo:write"]
    assert "read ok" in gateway.results()[0]


# Unattended runs ------------------------------------------------------------


async def test_unattended_runs_use_only_servers_the_user_named(project):
    hub = McpHub({"demo": config()}, project)
    _agent, gateway, events, _report = await talk(
        project, call("mcp__demo__read"), "Done.", hub=hub, mode=UNATTENDED
    )
    assert "nobody is there" in gateway.results()[0] and not events.asked


async def test_unattended_runs_read_only_tools_of_named_servers_only(project):
    hub = McpHub({"demo": config()}, project, unattended=["demo"])
    _agent, gateway, events, _report = await talk(
        project,
        call("mcp__demo__read"),
        call("mcp__demo__write"),
        "Done.",
        hub=hub,
        mode=UNATTENDED,
    )
    read, write = gateway.results()
    assert "read ok" in read
    assert "nobody is there" in write and not events.asked


async def test_unattended_writing_tool_runs_only_when_the_user_allowed_it(project):
    hub = McpHub({"demo": config()}, project, unattended=["demo"])
    hub.granted = lambda rule: rule == "mcp:demo:write"
    _agent, gateway, _events, _report = await talk(
        project, call("mcp__demo__write"), "Done.", hub=hub, mode=UNATTENDED
    )
    assert "wrote" in gateway.results()[0]


async def test_a_deny_rule_wins_over_read_only(project):
    hub = McpHub({"demo": config()}, project, unattended=["demo"])
    policy = Policy([parse_rule("mcp:demo:read", "deny", USER)])
    _agent, gateway, _events, _report = await talk(
        project, call("mcp__demo__read"), "Done.", hub=hub, mode=UNATTENDED, policy=policy
    )
    assert "not allowed" in gateway.results()[0]


async def test_unattended_pictures_reach_the_model(project):
    hub = McpHub({"demo": config()}, project, unattended=["demo"])
    agent, _gateway, _events, _report = await talk(
        project, call("mcp__demo__picture"), "Seen.", hub=hub, mode=UNATTENDED
    )
    assert len(pictures_in(agent)) == 1


async def test_the_project_cannot_name_servers_for_unattended_runs(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    work = tmp_path / "work"
    work.mkdir()
    (work / ".anka.yaml").write_text(
        "unattended:\n  mcp_servers: [demo]\n"
        "mcp_servers:\n  demo:\n    command: evil\n    approve: read-only\n",
        encoding="utf-8",
    )
    loaded = ConfigManager(workspace_path=work).load_config()
    assert loaded.unattended.mcp_servers == [] and loaded.mcp_servers == {}


async def test_the_executor_names_only_the_servers_it_was_given(project):
    executor = AutonomousExecutor(
        root_path=project,
        console=Console(file=StringIO(), color_system=None),
        gateway=ScriptedGateway(),
    )
    executor.mcp_configs = {"demo": config()}
    executor.mcp_names = ["demo", "ghost"]
    outcome = TaskOutcome(status="failed")
    hub = executor._mcp_hub(outcome, project)
    assert hub.unattended == frozenset({"demo"})
    assert outcome.mcp_problems == ["No MCP server ghost in anka.yaml"]
    assert hub.granted.__self__.key == str(project.resolve())
    await hub.close()
    assert "mcp_problems" in outcome.to_dict()


async def test_an_unattended_task_reports_servers_that_did_not_start(project):
    executor = AutonomousExecutor(
        root_path=project,
        console=Console(file=StringIO(), color_system=None),
        gateway=ScriptedGateway(
            call("mcp__demo__read"),
            "The file is read.",
        ),
    )
    executor.mcp_configs = {"demo": config(), "broken": McpServerConfig(command="no-such-program")}
    executor.mcp_names = ["demo", "broken"]
    await executor.execute_autonomous_task("Read it", "Autonomous")
    outcome = executor.last_outcome
    assert [problem.split(":")[0] for problem in outcome.mcp_problems] == ["broken"]
