# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A plugin's servers and hooks: asked in the console once per file version, with No as default."""

import asyncio
import json

import pytest

from anka.agent import project_servers
from anka.agent.plugins import MARKER, plugins_root
from anka.cli import plain_words
from tests.unit.test_console import console_shell  # noqa: F401


def _plugin(home, name="tools", hooks=None):  # noqa: ARG001
    folder = plugins_root() / name
    folder.mkdir(parents=True)
    (folder / MARKER).write_text(json.dumps({"source": "local", "commit": "abc"}), encoding="utf-8")
    (folder / ".mcp.json").write_text(
        json.dumps(
            {"mcpServers": {"sample": {"command": "python3", "args": ["-V"]}}, "hooks": hooks or {}}
        ),
        encoding="utf-8",
    )
    return folder


@pytest.fixture
def home(tmp_path, monkeypatch):
    base = tmp_path / "home"
    base.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(base))
    return base


def test_the_console_asks_once_and_yes_turns_on_the_plugin(console_shell, home, monkeypatch):  # noqa: F811
    folder = _plugin(home)
    asked = []

    async def choose(question, options, default=""):
        asked.append(question)
        return "yes"

    monkeypatch.setattr(console_shell.screen, "choose_async", choose)
    asyncio.run(console_shell._ask_plugin_parts())
    asyncio.run(console_shell._ask_plugin_parts())  # The same file: not asked again.
    assert len(asked) == 1
    proposal = project_servers.read(folder)
    assert project_servers.approved(folder, proposal.digest)


def test_no_is_the_default_and_turns_nothing_on(console_shell, home, monkeypatch):  # noqa: F811
    folder = _plugin(home)

    async def choose(question, options, default=""):
        return ""

    monkeypatch.setattr(console_shell.screen, "choose_async", choose)
    asyncio.run(console_shell._ask_plugin_parts())
    assert not project_servers.approved(folder, project_servers.read(folder).digest)


def test_a_changed_file_asks_again(console_shell, home, monkeypatch):  # noqa: F811
    folder = _plugin(home)
    answers = []

    async def choose(question, options, default=""):
        answers.append(question)
        return "yes"

    monkeypatch.setattr(console_shell.screen, "choose_async", choose)
    asyncio.run(console_shell._ask_plugin_parts())
    (folder / ".mcp.json").write_text(
        json.dumps({"mcpServers": {"other": {"command": "python3", "args": ["-c", "pass"]}}}),
        encoding="utf-8",
    )
    asyncio.run(console_shell._ask_plugin_parts())
    assert len(answers) == 2
    assert project_servers.approved(folder, project_servers.read(folder).digest)


def test_a_plugin_without_servers_or_hooks_is_not_asked(console_shell, home, monkeypatch):  # noqa: F811
    folder = plugins_root() / "plain"
    folder.mkdir(parents=True)
    (folder / MARKER).write_text(json.dumps({"source": "local", "commit": "abc"}), encoding="utf-8")

    async def choose(question, options, default=""):
        raise AssertionError("must not be asked")

    monkeypatch.setattr(console_shell.screen, "choose_async", choose)
    asyncio.run(console_shell._ask_plugin_parts())


@pytest.mark.parametrize(
    "text",
    [
        "turn on the hooks of plugin tools",
        "allow the servers and hooks of plugin tools",
        "turn on the servers and hooks of the plugin tools",
        "tools eklentisinin kancalarını aç",
        "tools eklentisinin sunucu ve kancalarını aç",
    ],
)
def test_plain_sentences_start_the_allow(text):
    assert plain_words.pick(text) == ("plugins_allow", "tools")
