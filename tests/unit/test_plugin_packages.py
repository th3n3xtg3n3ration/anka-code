# ruff: noqa: F811
# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The packages that installed plugins start for their MCP servers are checked too; a bad one is
refused, and its plugin's servers can be switched off with a yes."""

import json
from types import SimpleNamespace

import pytest

from anka.agent import packages, project_servers
from anka.agent import plugins as agent_plugins
from anka.cli import packages_cmd
from tests.unit.test_packages import osv  # noqa: F401


@pytest.fixture(autouse=True)
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))


def _plugin(tmp_path, servers):
    folder = tmp_path / "demo"
    folder.mkdir()
    (folder / ".mcp.json").write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
    return SimpleNamespace(folder=folder, name="demo")


def test_npx_and_uvx_packages_are_read_from_the_plugins_server_file(tmp_path):
    plugin = _plugin(
        tmp_path,
        {
            "a": {"command": "npx", "args": ["-y", "@scope/pkg@1.2.3"]},
            "b": {"command": "uvx", "args": ["mcp-server-fetch"]},
            "c": {
                "command": "/usr/bin/tool",
                "args": ["x"],
            },  # Not a registry program: not checked.
        },
    )
    found = agent_plugins.package_installs(plugin)
    assert [(install.ecosystem, install.name, install.version) for install, _ in found] == [
        ("npm", "@scope/pkg", "1.2.3"),
        ("PyPI", "mcp-server-fetch", ""),
    ]


def test_a_plugin_with_no_server_file_has_no_packages(tmp_path):
    folder = tmp_path / "bare"
    folder.mkdir()
    assert agent_plugins.package_installs(SimpleNamespace(folder=folder, name="bare")) == []


def test_a_malware_match_names_its_plugin_and_no_clean_one(osv, tmp_path):  # noqa: F811
    url, _seen, answers = osv
    answers["evilpkg"] = {
        "vulns": [{"id": "MAL-2026-9", "summary": "bad", "database_specific": {"severity": "HIGH"}}]
    }
    bad = _plugin(tmp_path, {"x": {"command": "npx", "args": ["-y", "evilpkg"]}})
    clean_dir = tmp_path / "clean"
    clean_dir.mkdir()
    pairs = agent_plugins.package_installs(bad) + [(packages.Install("npm", "react"), "clean")]
    holes, _ = packages.check_online([install for install, _ in pairs], url)
    review = packages.Review(holes=holes)
    assert packages_cmd.refused_plugins(review, pairs) == ["demo"]


def test_switching_off_takes_back_the_plugins_approval(tmp_path, monkeypatch):
    folder = tmp_path / "demo"
    folder.mkdir()
    project_servers.approve(folder, "digest-1")
    assert project_servers.approved(folder, "digest-1")
    monkeypatch.setattr(
        agent_plugins, "installed", lambda: [SimpleNamespace(folder=folder, name="demo")]
    )
    packages_cmd.switch_off(["demo"])
    assert not project_servers.approved(folder, "digest-1")
