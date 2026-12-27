# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A request that the console runs again on a timer, as `/loop 5m <request>`."""

from __future__ import annotations

import asyncio
import re
import time
from typing import Awaitable, Callable

from anka.cli.language import t
from anka.company import rules as company_rules

# A run costs money, so the timer never runs faster than once a minute.
MIN_SECONDS = 60
DEFAULT_RUNS = 20
# Reasons the console shows for a stop; the console translates them.
REASON_LIMIT = "the run limit is reached"
REASON_BUDGET = "the session budget is used up"
POLL_SECONDS = 1.0
UNITS = {"s": 1, "m": 60, "h": 3600}
_INTERVAL = re.compile(r"^(\d+)\s*([smh])$", re.IGNORECASE)


def parse_interval(text: str) -> float:
    """Return the seconds of an interval such as 90s, 5m or 2h."""
    match = _INTERVAL.match(text.strip())
    if match is None:
        raise ValueError("the interval looks like 90s, 5m or 2h")
    seconds = int(match.group(1)) * UNITS[match.group(2).lower()]
    if seconds < MIN_SECONDS:
        raise ValueError("the shortest interval is 1m")
    return float(seconds)


class TimedLoop:
    """One request that runs again after each interval, until it is stopped."""

    def __init__(
        self,
        request: str,
        interval: float,
        runs: int = DEFAULT_RUNS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.request = request
        self.interval = interval
        self.runs_allowed = runs
        self.clock = clock
        self.runs = 0
        self.active = True
        self.reason = ""
        # Whether the console has told the user why the loop ended.
        self.announced = False
        self._next = clock() + interval

    def due(self, busy: bool) -> bool:
        """Whether the request should run now; never while another turn runs."""
        return self.active and not busy and self.clock() >= self._next

    def fired(self) -> None:
        self.runs += 1
        self._next = self.clock() + self.interval
        if self.runs >= self.runs_allowed:
            self.stop(REASON_LIMIT)

    def stop(self, reason: str) -> None:
        if self.active:
            self.active = False
            self.reason = reason


async def run_timer(
    timer: TimedLoop,
    busy: Callable[[], bool],
    spent: Callable[[], float],
    budget: float,
    fire: Callable[[str], None],
    sleep: Callable[[float], Awaitable[object]] = asyncio.sleep,
) -> None:
    """Hand the request to the console whenever it is due; stop when the budget is used up."""
    while timer.active:
        await sleep(POLL_SECONDS)
        if spent() >= budget:
            timer.stop(REASON_BUDGET)
        elif timer.due(busy()):
            refusal = company_rules.unattended_refusal(t("this timer"))
            if refusal:  # Stopped, not fired: the rule may change and the user can see why.
                timer.stop(refusal)
                return
            timer.fired()
            fire(timer.request)
