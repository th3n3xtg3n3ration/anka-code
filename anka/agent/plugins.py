# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plugins: commands, skills, and agents that others wrote, installed from Git or a folder.

This is the reading side. Installing is in anka/cli/plugins.py; it writes the folders read here.
A plugin's names always carry its name as a prefix, so they never replace a built-in one.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Tuple

from anka.workspace import config_root

KINDS = ("commands", "skills", "agents")
MANIFESTS = ("plugin.yaml", ".claude-plugin/plugin.json")
MARKER = ".anka-plugin.json"
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


@dataclass(frozen=True)
class Plugin:
    name: str
    source: str
    commit: str
    ref: str = ""
    version: str = ""
    description: str = ""
    commands: Tuple[str, ...] = ()
    skills: Tuple[str, ...] = ()
    agents: Tuple[str, ...] = ()
    left_out: Tuple[str, ...] = ()
    shows: Tuple[str, ...] = ()  # Pages, panels and commands from views.json; see plugin_views.

    @property
    def folder(self) -> Path:
        return plugins_root() / self.name

    @property
    def label(self) -> str:
        return f"plugin {self.name} from {self.source}"


def plugins_root() -> Path:
    return config_root() / "plugins"


def installed() -> List[Plugin]:
    """The plugins installed, by name; a folder without a valid record is not one."""
    root = plugins_root()
    found: List[Plugin] = []
    for folder in sorted(root.iterdir()) if root.is_dir() else []:
        if not folder.is_dir() or not NAME.fullmatch(folder.name):
            continue
        try:
            fields = json.loads((folder / MARKER).read_text(encoding="utf-8"))
            found.append(
                Plugin(
                    name=folder.name,
                    source=str(fields["source"]),
                    commit=str(fields["commit"]),
                    ref=str(fields.get("ref") or ""),
                    version=str(fields.get("version") or ""),
                    description=str(fields.get("description") or ""),
                    commands=tuple(fields.get("commands") or ()),
                    skills=tuple(fields.get("skills") or ()),
                    agents=tuple(fields.get("agents") or ()),
                    left_out=tuple(fields.get("left_out") or ()),
                    shows=tuple(fields.get("shows") or ()),
                )
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return found


def enabled(kind: str) -> List[Tuple[Plugin, Path]]:
    """Each installed plugin with the folder of one kind of its items, such as skills."""
    return [(plugin, plugin.folder / kind) for plugin in installed()]


# Programs that an MCP server of a plugin starts from a registry: npx from npm, uvx and pipx from PyPI.
RUNNERS = {"npx": "npm", "uvx": "PyPI", "pipx": "PyPI"}


def package_installs(plugin: Plugin) -> List[Tuple[Any, str]]:
    """The npm or PyPI packages that the plugin's MCP servers start, with the plugin's folder name.

    Read from the plugin's .mcp.json only; nothing is installed or started to find them.
    """
    from anka.agent.packages import Install

    try:
        data = json.loads((plugin.folder / ".mcp.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if not isinstance(servers, dict):
        return []
    found: List[Tuple[Any, str]] = []
    for spec in servers.values():
        if not isinstance(spec, dict) or not isinstance(spec.get("command"), str):
            continue
        ecosystem = RUNNERS.get(spec["command"].strip().lower())
        args = [arg for arg in spec.get("args") or [] if isinstance(arg, str)]
        names = [arg for arg in args if not arg.startswith("-")]
        if ecosystem is None or not names:
            continue
        # "pkg@1.2", or "@scope/pkg@1.2"; a name without a version is looked up as it is.
        name, version = names[0], ""
        if names[0].count("@") == (2 if names[0].startswith("@") else 1):
            name, _, version = names[0].rpartition("@")
        found.append((Install(ecosystem, name.lower(), version), plugin.name))
    return found
