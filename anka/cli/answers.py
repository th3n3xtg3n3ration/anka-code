# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Answers to one request, kept in place: /retry keeps the earlier answer beside the new one.

The answer the conversation goes on with is the one in the conversation; the others are kept in
the saved turn as ``variants`` and are never sent to the model. Only plain answers (no tool calls,
no changed files) are kept this way, so that nothing has to be undone to move between them.
"""

from __future__ import annotations

from typing import List, Tuple


def rotate(chosen: str, variants: List[str], step: int) -> Tuple[str, List[str]]:
    """The answer to go on with, and the others, after moving one step (+1 right, -1 left)."""
    ring = [chosen, *variants]
    shift = step % len(ring)
    ring = ring[shift:] + ring[:shift]
    return ring[0], ring[1:]
