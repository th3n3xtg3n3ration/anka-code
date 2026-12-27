# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tell the user when a run has been silent for long: no event from the model or its tools.

A run that waits for the user's answer or approval is not silent; it is asking. The watch
counts only the events that the agent sends, so a model that streams text or a tool that
prints output keeps it quiet.
"""

from __future__ import annotations

import time
from asyncio import sleep
from typing import Any, Callable, Optional

from anka.cli.language import t

# No event for this long: the user is told once, until the next event.
SILENT_SECONDS = 120.0
# How often the watch looks; the notice may come this late, never earlier than the limit.
CHECK_SECONDS = 15.0
# Calls the agent makes to wait for the user. Their time is not silence.
WAITING = frozenset({"approve", "ask"})


class SilenceWatch:
    """Remembers when the last event came; ``due`` is True once per silent stretch."""

    def __init__(
        self,
        events: Any,
        limit: float = SILENT_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._events = events
        self._limit = limit
        self._clock = clock
        self._last = clock()
        self._warned = False
        self._waiting = 0

    def touch(self) -> None:
        """An event came: the run is not silent, and a later silence is news again."""
        self._last = self._clock()
        self._warned = False

    def due(self) -> Optional[int]:
        """The minutes of silence when the user should be told now, else None."""
        if self._warned or self._waiting:
            return None
        quiet = self._clock() - self._last
        if quiet < self._limit:
            return None
        self._warned = True
        return int(quiet // 60)

    def view(self) -> "QuietEvents":
        """The events the agent sends through: each one touches the watch."""
        return QuietEvents(self)

    async def run(self, every: float = CHECK_SECONDS) -> None:
        """Look now and then until cancelled; tell the user about a silence once."""
        while True:
            await sleep(every)
            minutes = self.due()
            if minutes is not None:
                self._events.notice(
                    t(
                        "No news for {minutes} minutes. The model or a tool may be stuck: wait, "
                        "or press Esc to stop.",
                        minutes=minutes,
                    )
                )

    def _waiting_for(self, delta: int) -> None:
        self._waiting += delta
        self.touch()


class QuietEvents:
    """Stands in for the agent's events: every call counts as a sign of life."""

    def __init__(self, watch: SilenceWatch) -> None:
        self._watch = watch
        self._events = watch._events

    def __getattr__(self, name: str) -> Any:
        attribute = getattr(self._events, name)
        if not callable(attribute):
            return attribute
        if name in WAITING:
            return self._asked(attribute)

        def sent(*args: Any, **kwargs: Any) -> Any:
            self._watch.touch()
            return attribute(*args, **kwargs)

        return sent

    def _asked(self, attribute: Callable[..., Any]) -> Callable[..., Any]:
        async def asked(*args: Any, **kwargs: Any) -> Any:
            self._watch._waiting_for(1)
            try:
                return await attribute(*args, **kwargs)
            finally:
                self._watch._waiting_for(-1)

        return asked
