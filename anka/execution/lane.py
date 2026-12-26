# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The one place where tasks that run side by side meet."""

from __future__ import annotations

import asyncio
from typing import Optional


class Lane:
    """Only one task at a time copies the project or writes to it."""

    def __init__(self) -> None:
        # Raised with each applied change, so that others know theirs may no longer fit.
        self.version = 0
        self._lock: Optional[asyncio.Lock] = None

    @property
    def lock(self) -> asyncio.Lock:
        # Python 3.9 ties a lock to the loop it was made in.
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock
