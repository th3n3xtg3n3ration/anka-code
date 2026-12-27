# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/tidy: one model call rewrites the box's text into a clear request; the user still sends it.

Only when asked. The answer goes into the box, never to the agent: the user reads it and presses
Enter. A rewrite that is empty or many times longer than the first text is refused, so that a
model cannot add what the user did not ask for.
"""

from __future__ import annotations

from typing import Optional

SYSTEM = (
    "Rewrite the user's rough request as one clear request for a coding agent. Keep every detail, "
    "file name, number and instruction. Do not add anything the user did not say. Answer with the "
    "rewritten request only, in the language of the request."
)
MAX_TEXT = 4_000


def cleaned(answer: str, original: str) -> Optional[str]:
    """The rewrite to put in the box, or None when the answer is empty or runs away from the text."""
    text = answer.strip()
    if not text or len(text) > 3 * len(original) + 300:
        return None
    return text
