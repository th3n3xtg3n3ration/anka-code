# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The window's Lagari methods in the engine: the same refusals and answers as the console."""

import asyncio
from types import SimpleNamespace

import pytest

from anka.cli import acp
from anka.execution import lagari_jobs as jobs


class NoLagari:
    async def start(self):
        return []

    def server(self, name):
        return None


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    session = SimpleNamespace(mcp=NoLagari(), agent=SimpleNamespace(messages=[]))
    srv = object.__new__(acp.Server)
    srv._session = lambda params: session
    srv.session = session
    return srv


def run(coro):
    return asyncio.run(coro)


def test_the_status_without_lagari_says_so_and_has_the_console_fields(server):
    state = run(server._lagari_status(None, {"sessionId": "s"}))
    assert state["connected"] is False
    assert {"mode", "answered", "project", "agent", "verdict", "jobs"} <= set(state)


def test_a_start_without_lagari_is_refused_with_the_console_reason(server):
    with pytest.raises(acp.Refused) as failed:
        run(server._lagari_start(None, {"sessionId": "s", "text": "fiyatları düzelt"}))
    assert "No Lagari is connected" in str(failed.value)


def test_the_permission_takes_only_ask_or_limits(server):
    with pytest.raises(acp.Refused):
        run(server._lagari_permission(None, {"sessionId": "s", "mode": "always"}))
    run(server._lagari_permission(None, {"sessionId": "s", "mode": "ask"}))
    assert jobs.permission()["mode"] == "ask"


def test_a_choice_is_the_one_the_console_keeps(server):
    run(server._lagari_choose(None, {"sessionId": "s", "project": "shop", "agent": "writer"}))
    assert jobs.choice() == ("shop", "writer")
    with pytest.raises(acp.Refused):
        run(server._lagari_choose(None, {"sessionId": "s", "project": "../x", "agent": "writer"}))


def test_a_stop_needs_a_yes(server):
    with pytest.raises(acp.Refused):
        run(server._lagari_stop(None, {"sessionId": "s", "run": "1", "confirmed": False}))


def test_an_answer_that_is_missing_cannot_go_into_the_conversation(server):
    with pytest.raises(acp.Refused):
        run(server._lagari_here(None, {"sessionId": "s", "run": "9"}))
    assert server.session.agent.messages == []


def test_the_window_starts_the_servers_before_it_asks_lagari(server, monkeypatch):
    started = []

    class Hub(NoLagari):
        async def start(self):
            started.append(True)
            return []

    server.session.mcp = Hub()
    run(server._lagari_status(None, {"sessionId": "s"}))
    assert started == [True]
