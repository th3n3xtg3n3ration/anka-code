# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/find WORDS: the places of this conversation that have the words, newest first.

What is searched is in memory: the requests, the answers, the commands and their output, also
before a summary, and the whole of each result that was cut and kept. No model is asked.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional

from anka.agent.tools import KEPT_PREFIX
from anka.conversation.session import _around, _fold

# Eight places are enough for a menu; the newest are the ones that are asked for.
MAX_HITS = 8
KEPT = re.compile(re.escape(KEPT_PREFIX) + r"([0-9a-f]{8})")


@dataclass(frozen=True)
class Place:
    """One text of the conversation: its request number (0 before any), what it is, its whole text."""

    request: int
    kind: str
    text: str
    # True for the whole of a result that was cut in the conversation and kept.
    kept: bool = False


@dataclass(frozen=True)
class Hit:
    place: Place
    snippet: str


def places(agent) -> List[Place]:
    """Every text of the conversation, oldest first; a kept result comes after the text that cut it."""
    found: List[Place] = []
    request = 0
    earlier = [message for step in agent.compactions for message in step.messages]
    for message in [*earlier, *agent.messages]:
        role = getattr(message.role, "value", message.role)
        content = message.content or ""
        if role == "user" and "typed" in message.metadata:
            request += 1
            found.append(Place(request, "request", str(message.metadata["typed"] or "")))
            continue
        if role == "user":
            kind = "note"
        elif role == "assistant":
            kind = "answer"
        else:
            kind = str(message.metadata.get("name") or "tool")
        found.append(Place(request, kind, content))
        for kept_id in KEPT.findall(content):
            whole = _read_kept(agent, kept_id)
            if whole:
                found.append(Place(request, kind, whole, kept=True))
    return found


def _read_kept(agent, kept_id: str) -> Optional[str]:
    read = getattr(agent.toolbox, "kept", None)
    return read(kept_id) if read is not None else None


def search(agent, words: str) -> List[Hit]:
    """The newest places, at most MAX_HITS, whose text has the words; case and Turkish letters fold."""
    needle = _fold(" ".join(words.split()))
    if not needle:
        return []
    hits: List[Hit] = []
    for place in reversed(places(agent)):
        snippet = _around(place.text, needle)
        if snippet:
            hits.append(Hit(place, snippet))
            if len(hits) >= MAX_HITS:
                break
    return hits
