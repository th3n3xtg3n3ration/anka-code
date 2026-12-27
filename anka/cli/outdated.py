# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Saved settings that still hold a default an earlier version had and this one has changed.

A setting is only listed when its saved value equals the old default exactly, type included, so
that `true` is never taken for `1`. The list starts empty: no default of a setting that exists
today has changed since the settings file took its present form. Each later change adds a line
to RETIRED, with the version in which the new default came.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from anka.cli.config.manager import ConfigError, ConfigManager

# Dotted setting -> {old default: version in which it stopped being the default}.
RETIRED: Dict[str, Dict[Any, str]] = {}


def _same(left: Any, right: Any) -> bool:
    return type(left) is type(right) and left == right


def find(
    data: Dict[str, Any], retired: Optional[Dict[str, Dict[Any, str]]] = None
) -> List[Tuple[str, Any, str]]:
    """Each saved setting that holds an old default: (dotted name, value, version)."""
    table = RETIRED if retired is None else retired
    found: List[Tuple[str, Any, str]] = []

    def walk(node: Dict[str, Any], prefix: str) -> None:
        for key, value in node.items():
            name = f"{prefix}{key}"
            if isinstance(value, dict):
                walk(value, name + ".")
                continue
            for old, version in table.get(name, {}).items():
                if _same(value, old):
                    found.append((name, value, version))

    walk(data, "")
    return found


def scan(workspace: Optional[Path] = None) -> Tuple[List[str], List[str]]:
    """Lines for the global and the project settings files, and the problems met reading them."""
    manager = ConfigManager(workspace)
    lines: List[str] = []
    problems: List[str] = []
    for path in (manager.global_config_path, manager.workspace_config_path):
        if not path.is_file():
            continue
        try:
            data = manager._parse_yaml(path)
        except ConfigError as exc:
            problems.append(str(exc))
            continue
        for name, value, version in find(data):
            lines.append(f"{path}: {name} = {value!r} (default changed in {version})")
    return lines, problems
