# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Check-ins: a short page of what finished or waits in a project over a day or a week.

It is made from the same records as /away, with no model, so it costs nothing and sends nothing.
It only reads; the page is text for the user to see, and it is cut to a fixed size.
"""

from __future__ import annotations

from pathlib import Path

from anka.cli import away
from anka.cli.language import t

PERIODS = {"day": 86400.0, "week": 7 * 86400.0}
# A check-in is shown as a notice, so it is kept short however many items there are.
MAX_CHARS = 1500


def title(period: str) -> str:
    if period == "week":
        return t("Weekly check-in")
    return t("Daily check-in")


def page(root: Path, period: str, now: float) -> str:
    """The check-in for the last day or week, as lines: a title and what the page of /away says."""
    if period not in PERIODS:
        raise ValueError(t("A check-in is day or week"))
    since = now - PERIODS[period]
    found = away.gather(root, since)
    text = "\n".join([title(period), *away.lines(found, since)])
    return text[:MAX_CHARS]
