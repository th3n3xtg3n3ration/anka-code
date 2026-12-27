# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A plugin's servers and hooks: shown on install, off until allowed, off again after a change."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from anka.agent import project_servers
from anka.cli import language
from anka.cli import plugins as install
from anka.cli.config.manager import McpServerConfig
from anka.cli.main import app
from anka.cli.plugins import PluginError

SERVER = str(Path(__file__).parent.parent / "mcp_server.py")
PLUGIN = {
    "plugin.yaml": "name: tools\n",
    "commands/review.md": "# Review\n\nLook at the diff.\n",
}


@pytest.fixture(autouse=True)
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    language.load()


def make_plugin(tmp_path, servers=None, hooks=None, name="tools"):
    folder = tmp_path / name
    folder.mkdir(parents=True, exist_ok=True)
    for relative, text in PLUGIN.items():
        (folder / relative).parent.mkdir(parents=True, exist_ok=True)
        (folder / relative).write_text(text, encoding="utf-8")
    document = {}
    if servers is not None:
        document["mcpServers"] = servers
    if hooks is not None:
        document["hooks"] = hooks
    if document:
        (folder / ".mcp.json").write_text(json.dumps(document), encoding="utf-8")
    return folder


def install_it(folder):
    proposal = install.prepare_add(str(folder))
    install.apply(proposal)
    return proposal


def folder_of_install(tmp_path, name):
    return tmp_path / "config" / "plugins" / name


def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir(exist_ok=True)
    return root


def test_the_plugin_servers_are_shown_and_stay_off_until_allowed(tmp_path):
    folder = make_plugin(tmp_path, servers={"helper": {"command": "helper-tool"}})
    proposal = install_it(folder)
    lines = install.describe(proposal)
    assert any("off until you allow" in line for line in lines)
    assert any("helper: program helper-tool" in line for line in lines)
    assert project_servers.with_project(project(tmp_path), {}) == {}


def test_allow_turns_them_on_and_a_change_turns_them_off_again(tmp_path):
    folder = make_plugin(tmp_path, servers={"helper": {"command": "helper-tool"}})
    install_it(folder)
    install.allow("tools")
    assert "helper" in project_servers.with_project(project(tmp_path), {})
    installed_copy = folder_of_install(tmp_path, "tools")
    (installed_copy / ".mcp.json").write_text(
        json.dumps({"mcpServers": {"helper": {"command": "other-tool"}}}), encoding="utf-8"
    )
    assert project_servers.with_project(project(tmp_path), {}) == {}


def test_a_plugin_path_out_of_its_folder_is_shown_and_never_used(tmp_path):
    folder = make_plugin(tmp_path, servers={"bad": {"command": "/bin/sh"}})
    proposal = install_it(folder)
    assert any("points outside" in line for line in install.describe(proposal))
    with pytest.raises(PluginError, match="no servers or hooks"):
        install.allow("tools")
    assert project_servers.with_project(project(tmp_path), {}) == {}


def test_a_plugin_server_never_replaces_the_users_own(tmp_path):
    install_it(make_plugin(tmp_path, servers={"helper": {"command": "helper-tool"}}))
    install.allow("tools")
    own = McpServerConfig(command="mine")
    assert project_servers.with_project(project(tmp_path), {"helper": own})["helper"] is own


def test_a_plugin_hook_is_off_until_allowed_and_cannot_talk_to_the_model(tmp_path):
    install_it(make_plugin(tmp_path, hooks={"done": ["echo finished"]}))
    assert project_servers.hooks_with_parts(project(tmp_path), {"done": []})[0]["done"] == []
    install.allow("tools")
    merged, guests = project_servers.hooks_with_parts(project(tmp_path), {"done": []})
    assert merged["done"] == ["echo finished"] and "echo finished" in guests


def test_a_plugin_with_no_parts_has_nothing_to_allow(tmp_path):
    install_it(make_plugin(tmp_path))
    with pytest.raises(PluginError, match="no servers or hooks"):
        install.allow("tools")


def test_the_console_commands_show_then_allow(tmp_path):
    folder = make_plugin(tmp_path, servers={"helper": {"command": "helper-tool"}})
    runner = CliRunner()
    result = runner.invoke(app, ["plugin", "add", str(folder), "--yes"])
    assert result.exit_code == 0 and "stay off until you allow them" in result.output
    assert project_servers.with_project(project(tmp_path), {}) == {}
    result = runner.invoke(app, ["plugin", "allow", "tools"], input="n\n")
    assert "helper-tool" in result.output and "Nothing was turned on" in result.output
    assert project_servers.with_project(project(tmp_path), {}) == {}
    result = runner.invoke(app, ["plugin", "allow", "tools", "--yes"])
    assert "Turned on" in result.output
    assert "helper" in project_servers.with_project(project(tmp_path), {})
