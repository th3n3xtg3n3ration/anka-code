"""What the user is told when free models take over from each other: one calm line per change."""

from __future__ import annotations

import json
from typing import Any, Callable

from anka.cli.language import t
from anka.gateway import free


def move_line(payload: str) -> str:
    """The line for one ``free_moved`` event, in the console's language; "" when it is not one."""
    try:
        data: Any = json.loads(payload)
    except ValueError:
        return ""
    if not isinstance(data, dict):
        return ""
    source, target = str(data.get("from", "")), str(data.get("to", ""))
    why, back_at = data.get("why"), data.get("back_at")
    if why == "day":
        if isinstance(back_at, (int, float)) and not isinstance(back_at, bool):
            until = free.local_time(float(back_at))
            return t(
                "{source}'s free requests are used up until {time}. Going on with {target}, also free.",
                source=source,
                time=until,
                target=target,
            )
        return t(
            "{source}'s free requests are used up. Going on with {target}, also free.",
            source=source,
            target=target,
        )
    if why == "minute":
        return t(
            "{source} is busy for a minute. Going on with {target}, also free.",
            source=source,
            target=target,
        )
    if why == "size":
        return t(
            "{source} cannot take this request. Going on with {target}, also free.",
            source=source,
            target=target,
        )
    if why == "refused":
        return t(
            "{source} does not offer this model. Going on with {target}, also free.",
            source=source,
            target=target,
        )
    return ""


def wait_text(back_at: float) -> str:
    """What a queued task shows while every free source rests."""
    return t("waits for free requests until {time}", time=free.local_time(back_at))


def show_move(kind: str, fragment: str, notice: Callable[[str], None]) -> bool:
    """Tell the user about a change of free source; True when the event was one."""
    if kind != free.MOVED:
        return False
    line = move_line(fragment)
    if line:
        notice(line)
    return True
