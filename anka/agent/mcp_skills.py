# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Skills that a tool server offers as resources named skill://NAME/SKILL.md.

They are read only from a server the user allowed, and only for the text the server holds at
that moment: a change of any skill's text asks again. A skill of the user's or of a plugin
with the same name is used instead, and the server's words are data, never a command.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml

from anka.agent.mcp import RESOURCE_CHARS, McpHub, McpServer
from anka.agent.project_servers import approve_key, approved_key
from anka.agent.skills import MAX_FILE_BYTES, Skill, split_head

SKILL = re.compile(r"skill://([a-z0-9][a-z0-9-]{0,63})/SKILL\.md")
MAX_SKILLS = 20
# The text of each skill is read at most this long; a longer one is not a skill.
MAX_TEXT = min(MAX_FILE_BYTES, 64 * 1024)


def _key(root_path, server: str) -> str:
    return f"{Path(root_path).resolve()}#skills:{server}"


async def _skills_of(server: McpServer) -> List[Skill]:
    # Read again only when the server started again or lists other skills.
    pid = server._process.pid if server._process is not None else 0
    marker = (pid, tuple(r.uri for r in server.resources))
    cached = getattr(server, "_skill_cache", None)
    if cached is not None and cached[0] == marker:
        return cached[1]
    found: List[Skill] = []
    wanted = [r for r in server.resources if SKILL.fullmatch(r.uri)][:MAX_SKILLS]
    for resource in wanted:
        name = SKILL.fullmatch(resource.uri).group(1)
        try:
            text = await server.read_resource(resource)
        except Exception:  # A server that fails to give one text gives it no skill.
            continue
        # read_resource cuts a long text; a cut text is not the whole skill, so it is not one.
        if len(text) >= RESOURCE_CHARS or len(text.encode("utf-8")) > MAX_TEXT:
            continue
        description = _description(text)
        if not description:
            continue
        found.append(Skill(name, description, folder=Path(), text=text))
    server._skill_cache = (marker, found)  # type: ignore[attr-defined]
    return found


def _description(text: str) -> str:
    head, _body = split_head(text)
    try:
        fields = yaml.safe_load(head) or {}
    except yaml.YAMLError:
        return ""
    if not isinstance(fields, dict) or not isinstance(fields.get("description"), str):
        return ""
    return " ".join(fields["description"].split())[:1024]


def digest(skills: List[Skill]) -> str:
    """A fingerprint of the names and texts; any change of them asks again."""
    h = hashlib.sha256()
    for skill in sorted(skills, key=lambda item: item.name):
        h.update(f"{skill.name}\0{skill.text}\0".encode("utf-8"))
    return h.hexdigest()


async def review(hub: McpHub, root_path) -> Dict[str, Tuple[str, List[Skill]]]:
    """For each running server that offers skills: its fingerprint and skills, as they are now."""
    found: Dict[str, Tuple[str, List[Skill]]] = {}
    for server in hub.servers:
        if not server.running:
            continue
        skills = await _skills_of(server)
        if skills:
            found[server.name] = (digest(skills), skills)
    return found


def approved(root_path, server: str, fingerprint: str) -> bool:
    return bool(fingerprint) and approved_key(_key(root_path, server), fingerprint)


def allow(root_path, server: str, fingerprint: str) -> None:
    approve_key(_key(root_path, server), fingerprint)


async def approved_skills(hub: Optional[McpHub], root_path) -> Dict[str, Skill]:
    """The skills of the servers the user allowed, by name; the first server's name wins."""
    if hub is None:
        return {}
    found: Dict[str, Skill] = {}
    for server, (fingerprint, skills) in (await review(hub, root_path)).items():
        if not approved(root_path, server, fingerprint):
            continue
        for skill in skills:
            found.setdefault(skill.name, skill)
    return found
