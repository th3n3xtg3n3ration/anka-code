# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The memory graph of the window: notes as dots, and a line between two notes that name each other
or share at least two meaningful words. Only the notes' own text is used; nothing is run or sent."""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Set

MAX_NODES = 60
LABEL = 90
STOP = {
    "that",
    "this",
    "with",
    "from",
    "have",
    "which",
    "when",
    "your",
    "about",
    "they",
    "their",
    "there",
    "will",
    "into",
    "user",
    "uses",
    "also",
    "only",
    "than",
    "then",
    "been",
    "were",
    "what",
    "make",
    "like",
    "more",
    "some",
    "over",
    "would",
    "could",
    "should",
    "anka",
}


def _words(text: str) -> Set[str]:
    return {
        word
        for word in re.findall(r"[^\W\d_]+", text.lower())
        if len(word) >= 4 and word not in STOP
    }


def build(texts: List[str]) -> Dict[str, Any]:
    """Nodes and links for the notes, with positions on a circle (the page only draws them)."""
    notes = [" ".join(str(text).split()) for text in texts if str(text).strip()]
    shown = notes[:MAX_NODES]
    words = [_words(text) for text in shown]
    links = []
    for i, first in enumerate(shown):
        for j in range(i + 1, len(shown)):
            second = shown[j]
            named = first.lower() in second.lower() or second.lower() in first.lower()
            shared = len(words[i] & words[j])
            if named or shared >= 2:
                links.append({"a": i, "b": j, "why": "named" if named else "shared"})
    count = len(shown)
    nodes = []
    for index, text in enumerate(shown):
        angle = 2 * math.pi * index / max(count, 1) - math.pi / 2
        nodes.append(
            {
                "id": index,
                "label": text[:LABEL],
                "x": round(50 + 42 * math.cos(angle), 2),
                "y": round(50 + 42 * math.sin(angle), 2),
            }
        )
    return {
        "nodes": nodes,
        "links": links,
        "total": len(notes),
        "hidden": max(0, len(notes) - count),
    }
