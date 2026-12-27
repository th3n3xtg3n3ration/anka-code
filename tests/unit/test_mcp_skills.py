# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Skills that a tool server offers: asked first, read as data, and the user's own come first."""

import sys
from pathlib import Path

import pytest

from anka.agent import mcp_skills
from anka.agent.mcp import McpHub
from anka.agent.skills import SERVER_NOTE, find_skills
from anka.cli.config.manager import McpServerConfig
from anka.workspace import config_root
from tests.unit.test_console import console_shell  # noqa: F401

SERVER = str(Path(__file__).parent.parent / "mcp_server.py")


def skill_config():
    return McpServerConfig(command=sys.executable, args=[SERVER, "skills"])


@pytest.fixture(autouse=True)
def own_store(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))


@pytest.fixture
async def hub(tmp_path):
    hub = McpHub({"s": skill_config()}, tmp_path)
    assert await hub.start() == []
    yield hub
    await hub.close()


async def test_only_the_valid_skills_are_read(hub, tmp_path):
    found = await mcp_skills.review(hub, tmp_path)
    fingerprint, skills = found["s"]
    assert sorted(skill.name for skill in skills) == ["hidden", "tidy", "tidy-tests"]
    assert all(skill.text for skill in skills) and fingerprint


async def test_nothing_is_used_before_the_user_says_yes(hub, tmp_path):
    assert await mcp_skills.approved_skills(hub, tmp_path) == {}


async def test_a_yes_uses_the_skills_and_a_change_asks_again(hub, tmp_path):
    fingerprint, _skills = (await mcp_skills.review(hub, tmp_path))["s"]
    mcp_skills.allow(tmp_path, "s", fingerprint)
    skills = await mcp_skills.approved_skills(hub, tmp_path)
    assert {"tidy", "tidy-tests", "hidden"} <= set(skills)
    assert not mcp_skills.approved(tmp_path, "s", "some-other-fingerprint")


async def test_a_local_skill_wins_over_the_servers(hub, tmp_path):
    local = config_root() / "skills" / "tidy"
    local.mkdir(parents=True)
    (local / "SKILL.md").write_text("---\ndescription: Mine\n---\nMy way.\n", encoding="utf-8")
    fingerprint, _skills = (await mcp_skills.review(hub, tmp_path))["s"]
    mcp_skills.allow(tmp_path, "s", fingerprint)
    servers = await mcp_skills.approved_skills(hub, tmp_path)
    skills = find_skills(tmp_path, servers)
    assert skills["tidy"].description == "Mine"
    assert "tidy-tests" in skills


async def test_a_server_skill_is_data_and_is_one_file(hub, tmp_path):
    fingerprint, _skills = (await mcp_skills.review(hub, tmp_path))["s"]
    mcp_skills.allow(tmp_path, "s", fingerprint)
    skill = (await mcp_skills.approved_skills(hub, tmp_path))["hidden"]
    text = skill.read()
    assert SERVER_NOTE in text and "<U+202E>" in text and "\u202e" not in text
    with pytest.raises(RuntimeError, match="one file"):
        skill.read("other.md")


async def test_a_skill_from_a_server_that_is_not_running_is_not_offered(hub, tmp_path):
    fingerprint, _skills = (await mcp_skills.review(hub, tmp_path))["s"]
    mcp_skills.allow(tmp_path, "s", fingerprint)
    await hub.close()
    assert await mcp_skills.approved_skills(hub, tmp_path) == {}


async def test_the_console_asks_once_and_uses_the_skills_after_a_yes(console_shell, tmp_path):  # noqa: F811
    asked, answers = [], ["yes"]

    async def choose(title, options, selected=None, on_move=lambda _value: None):
        asked.append(title)
        return answers.pop(0) if answers else ""

    console_shell.screen.choose_async = choose
    console_shell.mcp = McpHub({"s": skill_config()}, console_shell.root_path)
    assert await console_shell.mcp.start() == []
    await console_shell._ask_server_skills()
    await console_shell._ask_server_skills()
    assert asked == ["Use them?"]
    assert {"tidy", "hidden"} <= set(
        await mcp_skills.approved_skills(console_shell.mcp, console_shell.root_path)
    )
    await console_shell.mcp.close()


async def test_a_no_uses_nothing_and_is_not_asked_again(console_shell):  # noqa: F811
    asked, answers = [], ["no"]

    async def choose(title, options, selected=None, on_move=lambda _value: None):
        asked.append(title)
        return answers.pop(0) if answers else ""

    console_shell.screen.choose_async = choose
    console_shell.mcp = McpHub({"s": skill_config()}, console_shell.root_path)
    assert await console_shell.mcp.start() == []
    await console_shell._ask_server_skills()
    await console_shell._ask_server_skills()
    assert len(asked) == 1
    assert await mcp_skills.approved_skills(console_shell.mcp, console_shell.root_path) == {}
    await console_shell.mcp.close()


async def test_the_question_never_starts_a_server(console_shell):  # noqa: F811
    asked = []

    async def choose(title, options, selected=None, on_move=lambda _value: None):
        asked.append(title)
        return "yes"

    console_shell.screen.choose_async = choose
    console_shell.mcp = McpHub({"s": skill_config()}, console_shell.root_path)
    await console_shell._ask_server_skills()
    assert asked == [] and not console_shell.mcp.started
    assert all(not server.running for server in console_shell.mcp.servers)


async def test_the_question_comes_when_the_servers_start(console_shell):  # noqa: F811
    asked = []

    async def choose(title, options, selected=None, on_move=lambda _value: None):
        asked.append(title)
        return "no"

    console_shell.screen.choose_async = choose
    console_shell.mcp = McpHub({"s": skill_config()}, console_shell.root_path)
    console_shell.mcp.after_start = console_shell._ask_server_skills
    await console_shell.mcp.start()
    assert asked == ["Use them?"]
    await console_shell.mcp.close()
