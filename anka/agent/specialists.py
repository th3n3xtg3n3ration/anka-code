# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Agents the user describes in a file: their own instructions, and a look at the project.

They read, search, and run commands that change nothing; what they find goes to the
agent that asked. The files have the format other coding agents use for theirs.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import yaml

from anka.agent import trust
from anka.agent.plugins import enabled
from anka.agent.skills import split_head
from anka.gateway.base import EFFORTS
from anka.workspace import config_root

FOLDERS = (".anka/agents", ".agents/agents", ".claude/agents")
MAX_AGENTS = 40
MAX_PROMPT_CHARS = 20_000
MAX_GRANTS = 20
# The kinds of step whose model the user may set; a file may only name one of them.
KINDS = ("plan", "write", "review", "subagents")
SPECIALIST_TOOLS = ("list_files", "read_file", "search", "code_map", "run_command")


@dataclass(frozen=True)
class Specialist:
    name: str
    description: str
    instructions: str
    path: Path
    # Only from the user's own folder: a project must not choose who gets paid.
    model: str = ""
    # From there only as well, because thinking harder costs more.
    effort: str = ""
    # What the file asks for: built-in tools and MCP servers. Only ever narrows what the parent has.
    tools: Tuple[str, ...] = ()
    servers: Tuple[str, ...] = ()
    # The kind of step it does, such as review: a wish only; the user's settings pick the model.
    kind: str = ""
    # Another coding agent, started with this command over ACP; only from the user's own folder.
    command: str = ""
    # Its network, as hosts only, through the proxy of the sandbox; none unless the user's file names them.
    hosts: Tuple[str, ...] = ()
    # A folder the agent may read in the sandbox, such as its own sign-in; from the user's file only.
    login: str = ""


def find_specialists(root_path: Path) -> Dict[str, Specialist]:
    """Return all agents by name; the project's own come first."""
    own = config_root() / "agents"
    found: Dict[str, Specialist] = {}
    own_projects = [root_path / name for name in FOLDERS] if trust.allowed(root_path) else []
    for place in [*own_projects, own, Path.home() / FOLDERS[2]]:
        for path in sorted(place.glob("*.md")) if place.is_dir() else []:
            item = _load(path, with_model=place == own)
            if item is not None and len(found) < MAX_AGENTS:
                found.setdefault(item.name, item)
    # A plugin's agents keep the plugin's name as prefix, and never choose a model or effort.
    for plugin, place in enabled("agents"):
        for path in sorted(place.glob("*.md")) if place.is_dir() else []:
            item = _load(path, with_model=False)
            if item is not None and len(found) < MAX_AGENTS:
                name = f"{plugin.name}:{item.name}"
                description = f"{item.description} ({plugin.label})"[:500]
                found.setdefault(name, replace(item, name=name, description=description))
    # A team's helpers, once the user accepted them: never with a model or a command.
    from anka.company import shared

    for place in shared.helper_places():
        for path in sorted(place.glob("*.md")) if place.is_dir() else []:
            item = _load(path, with_model=False)
            if item is not None and len(found) < MAX_AGENTS:
                found.setdefault(item.name, item)
    return found


def _load(path: Path, with_model: bool) -> Optional[Specialist]:
    try:
        head, body = split_head(path.read_text(encoding="utf-8"))
        fields: Any = yaml.safe_load(head)
        description = " ".join(str(fields["description"]).split())[:500]
        name = str(fields.get("name") or path.stem).strip().lower()
        model = str(fields.get("model") or "") if with_model else ""
        effort = str(fields.get("effort") or "").strip().lower() if with_model else ""
        tools = _names(fields.get("tools"))
        servers = _names(fields.get("servers"))
        kind = str(fields.get("kind") or "").strip().lower()
    except (OSError, UnicodeDecodeError, yaml.YAMLError, KeyError, TypeError, AttributeError):
        return None
    if not description or not body.strip() or len(name) > 64:
        return None
    if not name.replace("-", "").isalnum():
        return None
    # An unknown word counts as not set: the agent then works like the session.
    effort = effort if effort in EFFORTS else ""
    return Specialist(
        name,
        description,
        trust.show(body.strip())[:MAX_PROMPT_CHARS],
        path,
        model,
        effort,
        tools,
        servers,
        kind if kind in KINDS else "",
        str(fields.get("command") or "").strip() if with_model else "",
        _names(fields.get("hosts")) if with_model else (),
        str(fields.get("login") or "").strip() if with_model else "",
    )


def _names(value: Any) -> Tuple[str, ...]:
    """Names from a list or a comma-separated text; anything odd is left out."""
    items = value.split(",") if isinstance(value, str) else value if isinstance(value, list) else []
    names: List[str] = []
    for item in items:
        if not isinstance(item, str):
            continue
        name = item.strip().lower()
        if name and len(name) <= 80 and all(char.isalnum() or char in "_-.:" for char in name):
            names.append(name)
    return tuple(dict.fromkeys(names))[:MAX_GRANTS]


def grant(
    item: Specialist,
    parent_tools: Sequence[str],
    parent_servers: Sequence[str],
    ceiling: Sequence[str] = SPECIALIST_TOOLS,
) -> Tuple[Tuple[str, ...], Tuple[str, ...], List[str]]:
    """What a helper may use: its file's tools and servers, never more than the parent has now.

    Built-in tools stay within the ceiling of the kind of agent: SPECIALIST_TOOLS for a helper,
    which may run commands that change nothing; READ_TOOLS for a read sub-agent. Returns the tools, the servers, and what was asked for but is not granted.
    """
    wanted = item.tools or tuple(ceiling)
    tools = tuple(name for name in ceiling if name in wanted and name in parent_tools)
    servers = tuple(name for name in item.servers if name in parent_servers)
    missing = [name for name in item.tools if name not in tools]
    missing += [name for name in item.servers if name not in servers]
    return tools, servers, missing


def specialist_spec(agents: Sequence[Specialist]) -> Dict[str, Any]:
    listed = "\n".join(f"- {item.name}: {item.description}" for item in agents)
    return {
        "name": "ask_agent",
        "description": "Give a task to a specialized agent the user set up, and get its report. "
        "It can read the project and run commands that change nothing, but knows nothing about "
        "this conversation, so the task must be complete. Use one when its description fits, or "
        f"when the user names it. Available:\n{listed}",
        "parameters": {
            "type": "object",
            "properties": {
                "agent": {"type": "string", "enum": [item.name for item in agents]},
                "task": {"type": "string", "description": "What to do, with all it must know"},
                "wait": {
                    "type": "boolean",
                    "description": "false: keep working meanwhile; the answer comes as a message "
                    "when ready. Default true: wait for the answer now.",
                },
            },
            "required": ["agent", "task"],
        },
    }
