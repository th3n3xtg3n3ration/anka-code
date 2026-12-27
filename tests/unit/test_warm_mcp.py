# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Keep-ready starts the user's own tool servers in the background: only those, never one that asks."""

import asyncio

import pytest

from anka.agent.mcp import McpHub, McpServer, warm
from anka.cli.config.manager import McpServerConfig
from tests.unit.test_mcp import config


async def test_the_users_own_program_starts_in_the_background_and_the_hub_is_not_marked_started(
    tmp_path,
):
    hub = McpHub({"demo": config()}, tmp_path)
    try:
        await warm(hub)
        assert hub.server("demo").running
        assert hub.started is False
    finally:
        await hub.close()


async def test_a_start_while_the_warm_up_runs_waits_and_starts_nothing_twice(tmp_path, monkeypatch):
    spawned = []
    connect = McpServer._connect

    async def counting(self):
        spawned.append(self.name)
        await connect(self)

    monkeypatch.setattr(McpServer, "_connect", counting)
    hub = McpHub({"demo": config()}, tmp_path)
    try:
        warming = asyncio.ensure_future(warm(hub))
        await asyncio.sleep(0)  # The warm-up has begun and is in flight.
        assert await hub.start() == []
        await warming
        assert spawned == ["demo"]
        assert hub.started is True and hub.server("demo").running
    finally:
        await hub.close()


async def test_a_server_reached_by_an_address_is_left_alone(tmp_path):
    hub = McpHub({"web": McpServerConfig(url="http://127.0.0.1:9/mcp")}, tmp_path)
    await warm(hub)
    server = hub.server("web")
    assert not server.running
    assert server.error == ""  # Nothing was tried, so nothing failed.


async def test_a_switched_off_server_is_not_started(tmp_path):
    hub = McpHub({"demo": config(enabled=False)}, tmp_path)
    await warm(hub)
    assert hub.servers == []


async def test_a_server_that_fails_is_not_hidden_and_a_later_start_tries_again(tmp_path):
    hub = McpHub({"broken": McpServerConfig(command="/no/such/program-anka")}, tmp_path)
    await warm(hub)
    assert hub.server("broken").error
    assert hub.warming is None
    problems = await hub.start()
    assert problems and problems[0].startswith("broken:")


async def test_nobody_is_asked_during_the_warm_up_and_the_question_is_put_back_after(tmp_path):
    hub = McpHub({"demo": config()}, tmp_path)

    async def ask(*_arguments, **_options):
        raise AssertionError("the warm-up asked the user something")

    hub.ask = ask
    try:
        await warm(hub)
        server = hub.server("demo")
        assert server.running
        assert server.on_elicit == hub._elicit  # Restored for the user's own later calls.
    finally:
        await hub.close()


@pytest.mark.parametrize("name", ["demo"])
async def test_the_warm_up_can_be_cancelled_at_the_end_of_a_session(tmp_path, name):
    hub = McpHub({name: config(start_seconds=60)}, tmp_path)
    warming = asyncio.ensure_future(warm(hub))
    await asyncio.sleep(0)
    warming.cancel()
    with pytest.raises(asyncio.CancelledError):
        await warming
    await hub.close()
