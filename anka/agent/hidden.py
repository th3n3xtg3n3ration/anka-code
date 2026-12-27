# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Keys that a command prints: they are hidden before the model, the screen, or a saved result sees them.

The known values are the keys Anka holds and the environment values named like one. Text that
looks like a key is masked too. Nothing is hidden from the user's own files: an edit copies text
from what was read, so only what a command printed is changed here.
"""

from __future__ import annotations

from typing import List, Sequence

from anka.screen.privacy import hide_known, redact


def known_values() -> List[str]:
    """The secret values to hide; none when they cannot be read, and the patterns still apply."""
    try:
        from anka.cli.machine import known_secrets

        return known_secrets()
    except Exception:  # A broken key store must not show what it holds, nor stop the output.
        return []


def hide(text: str, secrets: Sequence[str]) -> str:
    return hide_known(text, secrets) if text else text


def hide_exact(text: str, secrets: Sequence[str]) -> str:
    """Only the exact values, longest first. A file keeps its other text, so an edit still matches."""
    out = text
    for secret in sorted((item for item in secrets if item), key=len, reverse=True):
        out = out.replace(secret, "[hidden]")
    return out


def holds_key(text: str) -> bool:
    """Whether the text holds something the screen would mask as a key: a provider key or a secret pair."""
    return bool(text) and redact(text) != text
