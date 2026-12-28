# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Providers whose key was refused in this run, so that the start line does not call them ready.

Only the status is kept, never the key. A new key saved with /login lifts the refusal.
"""

from __future__ import annotations

import threading
from typing import Dict, List

_lock = threading.Lock()
_refused: Dict[str, int] = {}


def refuse(provider: str, status: int) -> None:
    """Remember that the provider refused the key (401) in this run."""
    with _lock:
        _refused[provider] = status


def refused(provider: str) -> bool:
    with _lock:
        return provider in _refused


def refused_names() -> List[str]:
    with _lock:
        return sorted(_refused)


def clear(provider: str) -> None:
    """A key was saved again: the provider is tried again from the next request."""
    with _lock:
        _refused.pop(provider, None)
