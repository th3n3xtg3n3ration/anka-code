# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A transient live region that draws only on the event loop's thread."""

from __future__ import annotations

import asyncio
from typing import Callable, Optional

from rich.console import Console, RenderableType
from rich.live import Live

INTERVAL_SECONDS = 0.08


class LiveRegion:
    """Redraw while an event loop runs.

    Rich's own refresh thread can draw between another thread's measuring and
    writing of the region, which leaves stale lines on screen. Everything here
    prints from the loop's thread, so redrawing there too avoids the race.
    """

    def __init__(self, console: Console, render: Callable[[], RenderableType]) -> None:
        self._live = Live(
            get_renderable=render,
            console=console,
            auto_refresh=False,
            transient=True,
            vertical_overflow="crop",
        )
        self._task: Optional[asyncio.Task[None]] = None

    def start(self) -> None:
        self._live.start()
        try:
            self._task = asyncio.get_running_loop().create_task(self._redraw())
        except RuntimeError:
            self._live.refresh()  # Without a loop there is nothing to animate.

    def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            self._task = None
        self._live.stop()

    async def _redraw(self) -> None:
        while True:
            self._live.refresh()
            await asyncio.sleep(INTERVAL_SECONDS)
