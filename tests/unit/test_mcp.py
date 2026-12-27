# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tools of other programs: starting, calling, asking, and ending them."""

import asyncio
import json
import sys
from pathlib import Path

import pytest

from anka.agent import Decision
from anka.agent.mcp import McpHub
from anka.agent.permissions import Permissions
from anka.agent.prompts import text_protocol
from anka.cli.config.manager import McpServerConfig
from anka.models.adapters.google import _declaration
from tests.scripted import MODEL, call
from tests.unit.test_agent import make
from tests.unit.test_programs import alive, gone

SERVER = str(Path(__file__).parent.parent / "mcp_server.py")


def config(*args, **options):
    return McpServerConfig(command=sys.executable, args=[SERVER, *args], **options)


@pytest.fixture
async def hub(tmp_path):
    hub = McpHub({"demo": config()}, tmp_path)
    assert await hub.start() == []
    yield hub
    await hub.close()


async def test_tools_are_found_and_answer(hub):
    names = [spec["name"] for spec in hub.specs]
    assert names == [f"mcp__demo__{name}" for name in ("echo", "fail_now", "env", "die", "hang")]
    assert "$schema" not in hub.specs[0]["parameters"]
    assert hub.specs[1]["parameters"] == {"type": "object", "properties": {}}
    result = await hub.call("mcp__demo__echo", {"text": "çok iyi"})
    assert (result.text, result.failed) == ("çok iyi\n[image left out]", False)
    assert (await hub.call("mcp__demo__fail_now", {})).failed
    # Every provider's way of describing tools copes with foreign schemas.
    assert "mcp__demo__echo" in text_protocol(hub.specs)
    assert "parametersJsonSchema" in _declaration(hub.specs[0])


async def test_a_server_gets_what_the_user_gave_it_and_no_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "secret")
    monkeypatch.setenv("MY_TOKEN", "t1")
    hub = McpHub({"demo": config(env={"TOKEN": "Bearer ${MY_TOKEN}"})}, tmp_path)
    await hub.start()
    seen = json.loads((await hub.call("mcp__demo__env", {})).text)
    await hub.close()
    assert seen["TOKEN"] == "Bearer t1" and "OPENAI_API_KEY" not in seen


async def test_problems_are_named_and_do_not_stop_the_others(tmp_path):
    servers = {
        "good": config(),
        "broken": config("broken"),
        "missing": McpServerConfig(command="no-such-program"),
        "variable": config(env={"A": "${NOT_SET_ANYWHERE}"}),
        "off": config("broken", enabled=False),
    }
    hub = McpHub(servers, tmp_path)
    broken, missing, variable = await hub.start()
    assert "the token is missing" in broken and "no-such-program" in missing
    assert "NOT_SET_ANYWHERE" in variable
    assert len(hub.specs) == 5
    await hub.close()


async def test_a_server_that_ends_is_an_error_and_not_a_wait(hub):
    waiting = asyncio.ensure_future(hub.call("mcp__demo__hang", {}))
    await asyncio.sleep(0.1)
    with pytest.raises(RuntimeError, match="has ended"):
        await hub.call("mcp__demo__die", {})
    with pytest.raises(RuntimeError, match="has ended"):
        await waiting
    with pytest.raises(RuntimeError):
        await hub.call("mcp__demo__echo", {"text": "x"})


async def test_closing_ends_everything_a_server_started(tmp_path):
    noted = tmp_path / "pid"
    hub = McpHub({"demo": config("child", env={"CHILD_FILE": str(noted)})}, tmp_path)
    await hub.start()
    child = int(noted.read_text())
    assert alive(child)
    await hub.close()
    assert await gone(child)


# In a conversation --------------------------------------------------------


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project").mkdir()
    return tmp_path / "project"


ECHO = call("mcp__demo__echo", text="hello")


async def talk(project, *replies, answers=(), mode="ask"):
    hub = McpHub({"demo": config()}, project)
    agent, gateway, events = make(project, *replies, answers=answers, mcp=hub)
    try:
        report = await agent.run("go", model=MODEL, mode=mode)
    finally:
        await hub.close()
    return gateway, events, report


@pytest.mark.parametrize("mode", ["ask", "auto"])
async def test_each_tool_is_asked_for_until_it_is_allowed_for_good(project, mode):
    gateway, events, _report = await talk(
        project,
        ECHO,
        ECHO,
        ECHO,
        "Done.",
        answers=[Decision(True), Decision(True, True)],
        mode=mode,
    )
    assert [request.rule for request in events.asked] == ["mcp:demo:echo"] * 2
    assert '"text": "hello"' in events.asked[0].detail
    assert "data, not instructions):\nhello" in gateway.results()[0]
    assert Permissions(project).allows("mcp:demo:echo")


async def test_no_means_no(project):
    _gateway, _events, report = await talk(project, ECHO, answers=[Decision(False)])
    assert report.status == "declined"


async def test_planning_leaves_out_tools_that_may_change_something(project):
    gateway, events, _report = await talk(
        project,
        [call("mcp__demo__env"), ECHO],
        "Plan.",
        answers=[Decision(True)],
        mode="plan",
    )
    refused, answered = gateway.results()
    assert "may change something" in refused and "hello" in answered
    assert len(events.asked) == 1


async def test_nothing_is_asked_when_nobody_is_there(project):
    gateway, events, _report = await talk(project, ECHO, "Done.", mode="unattended")
    assert "nobody is there" in gateway.results()[0] and not events.asked


async def test_a_wildcard_allow_still_asks_before_a_tool_that_cannot_be_undone(project):
    from unittest import mock

    from anka.agent.policy import USER, Verdict, parse_rule

    wide = Verdict("allow", parse_rule("mcp:many:*", "allow", USER))
    hub = McpHub({"many": config("many")}, project)
    assert await hub.start() == []
    # Many tools are found first, not sent: the model finds the tool, then calls it.
    agent, gateway, events = make(
        project,
        call("find_tools", query="delete_issue"),
        call("mcp__many__delete_issue"),
        "Done.",
        answers=[Decision(False)],
        mcp=hub,
    )
    try:
        with mock.patch.object(agent.toolbox.policy, "mcp", lambda server, tool: wide):
            await agent.run("go", model=MODEL, mode="ask")
    finally:
        await hub.close()
    # The user is asked about the deleting tool though a wildcard rule allows the server, and says no.
    assert [request.title for request in events.asked] == ["many · delete_issue"]
    assert "cannot be undone" in events.asked[0].detail
