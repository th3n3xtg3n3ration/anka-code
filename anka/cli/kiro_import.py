# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`anka import kiro`: the tool servers of Kiro's own settings, brought into Anka's settings file.

Only the user's own Kiro file in their home folder is read: a project's copy could name a program
to start, and a project cannot choose that. Each server is read with the same rules as `/mcp add`,
so a key in its environment is refused rather than copied. Nothing starts; the user sees every
server and says yes before the settings file changes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Tuple

from anka.cli import settings as file_settings
from anka.cli.language import t
from anka.cli.mcp_console import Draft, parse

SETTINGS = Path(".kiro") / "settings" / "mcp.json"
MAX_BYTES = 1_000_000


@dataclass
class Plan:
    drafts: List[Draft] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)  # Each with the reason, in words.


def read(home: Path, root: Path) -> Plan:
    """What the Kiro file of this home folder holds, as drafts the user can read."""
    plan = Plan()
    path = home / SETTINGS
    if not path.is_file():
        return plan
    try:
        if path.stat().st_size > MAX_BYTES:
            raise ValueError("too large")
        data = json.loads(path.read_text(encoding="utf-8"))
        servers = data.get("mcpServers") if isinstance(data, dict) else None
        if not isinstance(servers, dict):
            raise ValueError("no mcpServers")
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        plan.skipped.append(t("{file} cannot be read: {problem}", file=str(path), problem=str(exc)))
        return plan
    for name, spec in servers.items():
        try:
            plan.drafts.append(parse(json.dumps({"mcpServers": {name: spec}}), root))
        except RuntimeError as exc:
            plan.skipped.append(f"{name}: {' '.join(str(exc).split())}")
    return plan


def take(plan: Plan, settings_path: Path, existing: List[str]) -> Tuple[List[str], List[str]]:
    """Write each server that is new; returns (names added, names left out with the reason)."""
    added: List[str] = []
    left: List[str] = []
    for draft in plan.drafts:
        if draft.name in existing or draft.name in added:
            left.append(f"{draft.name}: {t('a server with this name exists already')}")
            continue
        try:
            _before, after = file_settings.plan_server(settings_path, draft.name, draft.settings())
            file_settings.write_text(settings_path, after)
        except file_settings.SettingsError as exc:
            left.append(f"{draft.name}: {exc}")
            continue
        added.append(draft.name)
    return added, left
