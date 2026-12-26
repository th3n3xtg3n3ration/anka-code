# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""When a repeated task is due."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

UNITS = {"m": 60, "h": 3600, "d": 86_400, "w": 604_800}
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
USAGE = 'Use a time span such as 30m, 6h, or 1d, or a time such as 03:00 or "mon,fri 03:00"'


def next_time(rule: str, now: float) -> float:
    """Return when a rule applies next after ``now``; a ValueError explains a wrong one."""
    text = " ".join(rule.lower().split())
    span = re.fullmatch(r"(\d{1,4})\s?([mhdw])", text)
    if span:
        seconds = int(span[1]) * UNITS[span[2]]
        if seconds < 300:
            raise ValueError("The shortest time span is 5m")
        return now + seconds
    clock = re.fullmatch(r"(?:([a-z,]+) )?(\d{1,2}):(\d{2})", text)
    if not clock or int(clock[2]) > 23 or int(clock[3]) > 59:
        raise ValueError(USAGE)
    days = clock[1].split(",") if clock[1] else list(DAYS)
    if any(day not in DAYS for day in days):
        raise ValueError(USAGE)
    today = datetime.fromtimestamp(now)
    for ahead in range(8):
        moment = (today + timedelta(days=ahead)).replace(
            hour=int(clock[2]), minute=int(clock[3]), second=0, microsecond=0
        )
        if moment.timestamp() > now and DAYS[moment.weekday()] in days:
            return moment.timestamp()
    raise ValueError(USAGE)
