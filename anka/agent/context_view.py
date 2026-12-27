# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Where the tokens of the next request go, for /context.

The split counts characters, four to a token, so it is an estimate. The total the
model reports is shown next to it by the console, since only the model knows it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, List, Tuple

from anka.agent.instructions import Source, find
from anka.agent.mcp_find import FIND_TOOLS
from anka.agent.skills import find_skills

if TYPE_CHECKING:
    from anka.agent.engine import Agent


def _tokens(text: str) -> int:
    return len(text) // 4


@dataclass
class ContextSplit:
    """Estimated tokens per part of what a request sends."""

    system: int = 0
    instructions: List[Tuple[str, int]] = field(default_factory=list)
    # Every instruction file in use, also those sent later, so /context can say why.
    files: List[Source] = field(default_factory=list)
    skills: int = 0
    tools: int = 0
    mcp: int = 0
    conversation: int = 0

    @property
    def total(self) -> int:
        return (
            self.system
            + sum(tokens for _name, tokens in self.instructions)
            + self.skills
            + self.tools
            + self.mcp
            + self.conversation
        )


def split(agent: "Agent") -> ContextSplit:
    """Estimate each part of the next request; the parts add up to the total."""
    found = ContextSplit()
    for source in find(agent.root_path, agent.other_rules):
        found.files.append(source)
        if source.patterns:
            continue  # Sent later, with the tool results that need them.
        try:
            text = source.path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        found.instructions.append((source.name, _tokens(text)))
    listing = "\n".join(
        f"{skill.name}: {skill.description}"
        for skill in find_skills(agent.root_path, agent.toolbox.server_skills).values()
    )
    found.skills = _tokens(listing)
    mcp = agent.toolbox.mcp
    mcp_names = {spec["name"] for spec in mcp.specs} if mcp is not None else set()
    mcp_names.add(FIND_TOOLS)
    for spec in agent.toolbox.specs:
        size = _tokens(json.dumps(spec, ensure_ascii=False))
        if spec["name"] in mcp_names:
            found.mcp += size
        else:
            found.tools += size
    found.conversation = agent.conversation_size()
    # The rest of the system prompt: Anka's own text, the environment, and the notes.
    shares = found.skills + sum(tokens for _name, tokens in found.instructions)
    found.system = max(0, _tokens(agent.system_prompt) - shares)
    return found
