# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Finding MCP tools on demand, so that many servers do not cost tokens in every request.

When the tools of all servers together are small, the model gets them all, as before. Above
DEFER_ABOVE_TOKENS it gets find_tools instead: it names what it needs, and the tools found are
sent in full from the next request on, for the rest of the conversation.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Sequence

from anka.agent.mcp import McpTool

# Estimated tokens (characters, four to a token) of the tools of all servers, above which
# the model searches for them instead of getting them all.
DEFER_ABOVE_TOKENS = 3_000
FIND_TOOLS = "find_tools"
MAX_FOUND = 8
MAX_CATALOG_CHARS = 1_000
MAX_NAME_CHARS = 40
MAX_FOUND_DESCRIPTION_CHARS = 200
WORD = re.compile(r"[^\W_]+")
CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
UNSAFE = re.compile(r"[^A-Za-z0-9_-]")


def tokens_of(spec: Dict[str, Any]) -> int:
    return len(json.dumps(spec, ensure_ascii=False)) // 4


def deferred(specs: Sequence[Dict[str, Any]]) -> bool:
    """Whether these tools are too many to send with every request."""
    return sum(tokens_of(spec) for spec in specs) > DEFER_ABOVE_TOKENS


def find_spec(tools: Iterable[McpTool]) -> Dict[str, Any]:
    """The find_tools tool, naming each server and its tools as far as the limit allows."""
    by_server: Dict[str, List[str]] = {}
    for tool in tools:
        by_server.setdefault(tool.server, []).append(UNSAFE.sub("_", tool.name))
    # Every server gets its share, so that one with many tools does not hide the others.
    share = MAX_CATALOG_CHARS // max(1, len(by_server))
    lines = []
    for server, names in by_server.items():
        picked, used = [], len(server)
        for name in names:
            short = shortened(name, MAX_NAME_CHARS)
            used += len(short) + 2
            if used > share:
                break
            picked.append(short)
        left = len(names) - len(picked)
        if left:
            picked.append(f"... {left} more, search for them by words")
        lines.append(f"{server}: {', '.join(picked)}")
    listing = "\n".join(lines) or "(none)"
    description = (
        "Find the tools of the connected MCP servers that you need, by words for what you need. "
        "Tools are not sent until they are found. Each tool found can be used from the next "
        "step on, for the rest of this conversation. The tools by server:\n" + listing
    )
    return {
        "name": FIND_TOOLS,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Words for what you need, such as what the tool does",
                }
            },
            "required": ["query"],
        },
    }


def search(tools: Sequence[McpTool], query: str) -> List[McpTool]:
    """The tools that best match the words of the query, the best first, at most MAX_FOUND."""
    words = [word.lower() for word in WORD.findall(query)]
    scored = []
    for tool in tools:
        score = sum(
            3 * _hits(word, tool.name)
            + 2 * _hits(word, tool.server)
            + _hits(word, tool.description)
            for word in words
        )
        if score:
            scored.append((score, tool))
    scored.sort(key=lambda item: -item[0])  # Stable: equal matches keep the server's order.
    return [tool for _score, tool in scored[:MAX_FOUND]]


def _hits(word: str, text: str) -> int:
    """Two for each word of the text that is the word, one for each that begins alike."""
    found = 0
    for item in WORD.findall(CAMEL.sub(" ", text).lower()):
        alike = item.startswith(word) or word.startswith(item)
        if item == word:
            found += 2
        elif alike and min(len(item), len(word)) >= 4:
            found += 1
    return found


def shortened(text: str, limit: int) -> str:
    """One line of a server's description, cut to the limit."""
    line = " ".join(text.split())
    return line if len(line) <= limit else line[: limit - 3] + "..."
