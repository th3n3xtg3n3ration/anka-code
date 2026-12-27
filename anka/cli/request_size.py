# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""One warning line when a single request is a large part of what the model reads at once.

It only tells the user, before the request is sent; nothing is cut or asked. The estimate is the
one the summaries use: three characters to a token, the safe side for most languages.
"""

from __future__ import annotations

from typing import Optional

from anka.cli.language import t

CHARS_PER_TOKEN = 3
# From this share of the window on, the request is named as large.
LARGE_SHARE = 0.5


def estimate_tokens(text: str) -> int:
    return len(text) // CHARS_PER_TOKEN + 1


def warning(text: str, window: int) -> Optional[str]:
    """The line to show before sending, or None when the request is of a normal size."""
    if window <= 0:
        return None
    tokens = estimate_tokens(text)
    if tokens < window * LARGE_SHARE:
        return None
    return t(
        "This request is about {tokens} tokens, a large part of the {window} the model reads at once. /context shows the room; /compact makes room first.",
        tokens=tokens,
        window=window,
    )
