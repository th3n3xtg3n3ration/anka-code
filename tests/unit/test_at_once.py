# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""agents.at_once: how many sub-agents run side by side. Only the user may raise it."""

import asyncio
import os
from pathlib import Path

import pytest

from anka.agent.delegation import parse_tasks
from anka.agent.subagents import MAX_PARALLEL
from anka.cli.config import ConfigManager
from anka.cli.config.manager import ConfigError
from anka.conversation.tools import ToolError
from tests.scripted import MODEL, call
from tests.unit.test_agent import make, project  # noqa: F401
from tests.unit.test_subagent_batch import PARENT, batch, make_agent
from tests.unit.test_subagents import tool_results


def settings(tmp_path, user=None, project_file=None):
    if user is not None:
        (Path(os.environ["ANKA_CONFIG_DIR"]) / "anka.yaml").write_text(user, encoding="utf-8")
    if project_file is not None:
        (tmp_path / ".anka.yaml").write_text(project_file, encoding="utf-8")
    return ConfigManager(tmp_path).load_config().agents.at_once


def test_the_default_is_as_before(tmp_path):
    assert settings(tmp_path) == MAX_PARALLEL == 4


def test_the_user_can_raise_and_lower_it(tmp_path):
    assert settings(tmp_path, user="agents:\n  at_once: 6\n") == 6
    assert settings(tmp_path, user="agents:\n  at_once: 1\n") == 1


def test_a_project_can_lower_it_but_never_raise_it(tmp_path):
    assert settings(tmp_path, project_file="agents:\n  at_once: 2\n") == 2
    assert settings(tmp_path, project_file="agents:\n  at_once: 6\n") == 4
    assert (
        settings(tmp_path, user="agents:\n  at_once: 2\n", project_file="agents:\n  at_once: 6\n")
        == 2
    )
    assert (
        settings(tmp_path, user="agents:\n  at_once: 1\n", project_file="agents:\n  at_once: 6\n")
        == 1
    )


def test_a_value_outside_the_range_is_refused(tmp_path):
    with pytest.raises(ConfigError):
        settings(tmp_path, user="agents:\n  at_once: 7\n")


def test_the_per_call_limit_follows_the_setting():
    specialists = {}
    two = [{"task": "a", "mode": "read"}, {"task": "b", "mode": "read"}]
    three = [*two, {"task": "c", "mode": "read"}]
    assert len(parse_tasks({"tasks": three}, specialists, 3)) == 3
    with pytest.raises(ToolError, match="1 to 2 tasks"):
        parse_tasks({"tasks": three}, specialists, 2)
    with pytest.raises(ToolError, match="1 to 4 tasks"):
        parse_tasks({"tasks": [*three, *three[:2]]}, specialists)


async def test_the_agent_refuses_a_batch_larger_than_a_request_may_start(project):  # noqa: F811
    # Four tasks is the most one call may give, whatever the user allows; the model is told why.
    (Path(os.environ["ANKA_CONFIG_DIR"]) / "anka.yaml").write_text(
        "agents:\n  at_once: 6\n", encoding="utf-8"
    )
    tasks = [{"task": f"look at file {n}", "mode": "read"} for n in range(7)]
    agent, gateway, _events = make(project, call("delegate", tasks=tasks), "final")
    report = await agent.run("look", model="scripted")
    assert report.status == "done"
    assert any("1 to 6 tasks" in text for text in tool_results(gateway.requests[1]))
    assert agent.subagents.items == []


def count_runs(monkeypatch, wait_for=None):
    """Count the sub-agents running at the same time; ``wait_for`` holds each one until that many run."""
    from anka.agent import engine

    state = {"running": 0, "most": 0}
    gate = asyncio.Event()
    original = engine.Agent._run_subagent

    async def counted(self, *args, **kwargs):
        state["running"] += 1
        state["most"] = max(state["most"], state["running"])
        if wait_for is not None and state["running"] >= wait_for:
            gate.set()
        try:
            if wait_for is not None:
                await asyncio.wait_for(gate.wait(), 5)
            return await original(self, *args, **kwargs)
        finally:
            state["running"] -= 1

    monkeypatch.setattr(engine.Agent, "_run_subagent", counted)
    return state


def two_tasks_scripts():
    return {
        PARENT: [[batch(("task one", "read"), ("task two", "read"))], "ok"],
        "task one": ["one"],
        "task two": ["two"],
    }


async def test_two_sub_agents_run_at_the_same_time_when_the_user_allows_two(project, monkeypatch):  # noqa: F811
    (Path(os.environ["ANKA_CONFIG_DIR"]) / "anka.yaml").write_text(
        "agents:\n  at_once: 2\n", encoding="utf-8"
    )
    state = count_runs(monkeypatch, wait_for=2)
    agent, _gateway, _events = make_agent(project, two_tasks_scripts())
    report = await agent.run(PARENT, model=MODEL)
    assert report.status == "done" and state["most"] == 2
    assert [item.status for item in agent.subagents.items] == ["done", "done"]


async def test_one_at_a_time_when_the_user_allows_one(project, monkeypatch):  # noqa: F811
    (Path(os.environ["ANKA_CONFIG_DIR"]) / "anka.yaml").write_text(
        "agents:\n  at_once: 1\n", encoding="utf-8"
    )
    state = count_runs(monkeypatch)
    agent, _gateway, _events = make_agent(project, two_tasks_scripts())
    report = await agent.run(PARENT, model=MODEL)
    assert report.status == "done" and state["most"] == 1
