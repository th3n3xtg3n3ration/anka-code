# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A changed settings file restarts only the tool servers it changed, after their running call."""

import asyncio
import json
import sys
from pathlib import Path

import pytest

from anka.agent.mcp import McpHub, McpServer
from anka.cli.config.manager import McpServerConfig
from tests.unit.test_console import console_shell  # noqa: F401

SERVER = str(Path(__file__).parent.parent / "mcp_server.py")


def config(**options):
    return McpServerConfig(command=sys.executable, args=[SERVER], **options)


@pytest.fixture
async def hub(tmp_path):
    hub = McpHub({"a": config(), "b": config()}, tmp_path)
    assert await hub.start() == []
    yield hub
    await hub.close()


async def test_only_the_server_whose_settings_changed_restarts(hub):
    before_a, before_b = hub.server("a")._process, hub.server("b")._process
    touched = await hub.apply({"a": config(env={"X": "1"}), "b": config()})
    assert touched == ["a"]
    assert hub.server("a")._process is not before_a and hub.server("a").running
    assert hub.server("b")._process is before_b
    assert json.loads((await hub.call("mcp__a__env", {})).text)["X"] == "1"


async def test_the_same_settings_touch_nothing(hub):
    before = hub.server("a")._process
    assert await hub.apply({"a": config(), "b": config()}) == []
    assert hub.server("a")._process is before


async def test_removed_and_new_servers_stop_and_start_alone(hub):
    before_a = hub.server("a")._process
    touched = await hub.apply({"a": config(), "c": config()})
    assert sorted(touched) == ["b", "c"]
    assert hub.server("b") is None and hub.server("c").running
    assert hub.server("a")._process is before_a
    assert "mcp__c__echo" in hub.listed


async def test_a_disabled_server_is_stopped_like_a_removed_one(hub):
    touched = await hub.apply({"a": config(), "b": config(enabled=False)})
    assert touched == ["b"] and hub.server("b") is None


async def test_a_running_call_ends_before_its_server_restarts(hub):
    server = hub.server("a")
    before = server._process
    gate = asyncio.Event()
    real = McpServer.call

    async def slow(self, tool, arguments):
        await gate.wait()
        return await real(self, tool, arguments)

    server.call = slow.__get__(server, McpServer)
    waiting = asyncio.ensure_future(hub.call("mcp__a__echo", {"text": "x"}))
    await asyncio.sleep(0)
    applying = asyncio.ensure_future(hub.apply({"a": config(env={"X": "1"}), "b": config()}))
    for _ in range(20):
        await asyncio.sleep(0)
    assert server._process is before and not applying.done()
    gate.set()
    assert (await waiting).text.startswith("x")
    assert await applying == ["a"]
    restarted = hub.server("a")
    assert restarted is not server and restarted.running and restarted.config.env == {"X": "1"}


async def test_a_restart_that_fails_is_named_and_the_other_keeps_running(hub):
    touched = await hub.apply({"a": McpServerConfig(command="no-such-program-here"), "b": config()})
    assert touched == ["a"]
    assert hub.server("a").error and not hub.server("a").running
    assert hub.server("b").running


async def test_a_settings_file_that_cannot_be_read_keeps_the_servers(hub):
    def broken():
        raise ValueError("line 3 is not a setting")

    hub.source = broken
    before = hub.server("a")._process
    assert await hub.refresh() == []
    assert "line 3" in hub.settings_problem
    assert hub.server("a")._process is before and hub.server("a").running


async def test_a_good_file_clears_the_problem_and_applies(hub):
    hub.settings_problem = "old"
    hub.source = lambda: {"a": config(env={"X": "2"}), "b": config()}
    assert await hub.refresh() == ["a"]
    assert hub.settings_problem == ""


async def test_before_the_first_request_nothing_is_started(tmp_path):
    hub = McpHub({"a": config()}, tmp_path)
    assert await hub.apply({"b": config()}) == ["a", "b"]
    assert [server.name for server in hub.servers] == ["b"]
    assert hub.server("b")._process is None
    await hub.close()


def test_the_console_reads_the_settings_file_for_each_request(console_shell, tmp_path):  # noqa: F811
    path = tmp_path / "anka.yaml"
    console_shell.config_mgr.global_config_path = path
    path.write_text("mcp_servers:\n  demo:\n    command: prog\n", encoding="utf-8")
    assert console_shell._file_servers()["demo"].command == "prog"
    path.write_text("mcp_servers: {}\n", encoding="utf-8")
    assert console_shell._file_servers() == {}


async def test_a_broken_settings_file_is_named_on_each_request(console_shell, tmp_path):  # noqa: F811
    path = tmp_path / "anka.yaml"
    console_shell.config_mgr.global_config_path = path
    path.write_text("mcp_servers: [unclosed\n", encoding="utf-8")
    assert await console_shell.mcp.refresh() == []
    assert console_shell.mcp.settings_problem
