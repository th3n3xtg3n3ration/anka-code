# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What /copy takes from an answer: the answer itself, or the code blocks in it."""

from __future__ import annotations

import re
from typing import List

# A fenced block: the opening fence may name a language, which is not part of the code.
FENCE = re.compile(r"^[ \t]*```[^\n]*\n(.*?)^[ \t]*```[ \t]*$", re.DOTALL | re.MULTILINE)


def code_blocks(text: str) -> List[str]:
    """The code of each fenced block of an answer, in order; empty blocks are left out."""
    return [block.strip("\n") for block in FENCE.findall(text) if block.strip()]


def answer_back(answers: List[str], number: int) -> str:
    """The answer that is ``number`` from the end: 1 is the last, 2 the one before it."""
    return answers[-number] if 1 <= number <= len(answers) else ""


def first_line(block: str) -> str:
    """The first line of a block that has text on it, for a list to choose from."""
    return next((line.strip() for line in block.splitlines() if line.strip()), "")
