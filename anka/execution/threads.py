# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Work in threads that nobody abandons."""

from __future__ import annotations

import asyncio
import threading
from typing import Callable, Optional, TypeVar

T = TypeVar("T")


async def in_thread(work: Callable[[], T], stop: Optional[threading.Event] = None) -> T:
    """Run in a thread, and outlive a cancellation until the thread is done with the files.

    ``stop`` is set on cancellation, for work that can end early.
    """
    task = asyncio.ensure_future(asyncio.to_thread(work))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        if stop is not None:
            stop.set()
        await asyncio.wait({task})
        if not task.cancelled():
            task.exception()
        raise
