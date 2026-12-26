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
from typing import List, Tuple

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
                )
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return found


def enabled(kind: str) -> List[Tuple[Plugin, Path]]:
    """Each installed plugin with the folder of one kind of its items, such as skills."""
    return [(plugin, plugin.folder / kind) for plugin in installed()]
