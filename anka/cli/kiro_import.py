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
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Tuple

import yaml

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


AGENTS = Path(".kiro") / "agents"
MAX_AGENTS = 50
# Fields that would widen what the agent may do, or start programs: never copied, named instead.
WIDENING = ("allowedTools", "permissions", "toolsSettings", "hooks", "mcpServers")


@dataclass
class AgentPlan:
    # (name, text of the Anka helper file), ready to be checked and saved.
    agents: List[Tuple[str, str]] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)


def read_agents(home: Path) -> AgentPlan:
    """Kiro's own agents of the home folder, as Anka helpers: name, description and the prompt.

    Only plain prompts come over. A file prompt, a tool list, permissions or hooks are not copied,
    because they would give the helper more than Anka's own rules give. Each helper then runs with
    the rights of the session, as any helper does.
    """
    plan = AgentPlan()
    folder = home / AGENTS
    if not folder.is_dir():
        return plan
    for path in sorted(folder.glob("*.json"))[:MAX_AGENTS]:
        try:
            if path.stat().st_size > MAX_BYTES:
                raise ValueError("too large")
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            plan.skipped.append(
                t("{file} cannot be read: {problem}", file=path.name, problem=str(exc))
            )
            continue
        if not isinstance(data, dict):
            plan.skipped.append(f"{path.name}: {t('not an agent')}")
            continue
        name = str(data.get("name") or path.stem).strip().lower()
        description = " ".join(str(data.get("description") or "").split())[:500]
        prompt = data.get("prompt")
        held = [key for key in WIDENING if data.get(key)]
        if held:
            plan.skipped.append(
                f"{path.name}: {t('left out, it would widen rights: {fields}', fields=', '.join(held))}"
            )
            continue
        if not isinstance(prompt, str) or not prompt.strip() or prompt.startswith("file://"):
            plan.skipped.append(f"{path.name}: {t('only a prompt written in the file comes over')}")
            continue
        if not description or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", name):
            plan.skipped.append(f"{path.name}: {t('needs a description and a plain name')}")
            continue
        head = yaml.safe_dump({"name": name, "description": description}, allow_unicode=True)
        plan.agents.append((name, f"---\n{head}---\n{prompt.strip()}\n"))
    return plan


def take_agents(plan: AgentPlan) -> Tuple[List[str], List[str]]:
    """Save each agent as a helper, after checking that Anka reads it as one."""
    from anka.cli import helper

    saved: List[str] = []
    left: List[str] = []
    for name, text in plan.agents:
        try:
            checked, _text = helper._checked(text)
            helper.save_new(checked, text)
        except (helper.HelperError, OSError) as exc:
            left.append(f"{name}: {' '.join(str(exc).split())}")
            continue
        saved.append(name)
    return saved, left


def overview(home: Path, root: Path) -> Tuple[Plan, AgentPlan, List[str]]:
    """What the import would take, and every line to show before the user says yes."""
    from anka.cli.mcp_console import _shown

    plan = read(home, root)
    agents = read_agents(home)
    lines = [f"{draft.name}: {'; '.join(_shown(draft, root))}" for draft in plan.drafts]
    lines += [
        t("Agent {name}: kept as a helper, with its prompt only", name=name)
        for name, _text in agents.agents
    ]
    lines += [t("Left out: {problem}", problem=item) for item in plan.skipped + agents.skipped]
    return plan, agents, lines
