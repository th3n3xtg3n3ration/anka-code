# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Quiet hours: the time of day when notices wait (for example 22:00-08:00)."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Optional, Tuple

from anka.cli.language import t

_QUIET = re.compile(r"^(\d{1,2}):(\d{2})-(\d{1,2}):(\d{2})$")


def parse_quiet(text: str) -> Optional[Tuple[int, int]]:
    """Quiet hours such as 22:00-08:00 as minutes of the day; None when there are none."""
    word = text.strip()
    if not word:
        return None
    match = _QUIET.match(word)
    if match is None:
        raise ValueError(t("Quiet hours look like 22:00-08:00"))
    hours = [int(match[1]), int(match[3])]
    minutes = [int(match[2]), int(match[4])]
    if max(hours) > 23 or max(minutes) > 59:
        raise ValueError(t("Quiet hours look like 22:00-08:00"))
    start, end = (hours[i] * 60 + minutes[i] for i in (0, 1))
    if start == end:
        raise ValueError(t("Quiet hours need two different times"))
    return start, end


def is_quiet(quiet: str, now: float) -> bool:
    """Whether the time now is in the quiet hours; the hours may run over midnight."""
    span = parse_quiet(quiet)
    if span is None:
        return False
    start, end = span
    local = datetime.fromtimestamp(now)
    minute = local.hour * 60 + local.minute
    if start < end:
        return start <= minute < end
    return minute >= start or minute < end
