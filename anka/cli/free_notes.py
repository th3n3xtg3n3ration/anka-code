# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What the user is told when free models take over from each other: one calm line per change."""

from __future__ import annotations

import json
from typing import Any, Callable, List

from anka.cli.language import t
from anka.gateway import free

# Where a key is got; the page is only opened when the user says yes.
SITES = {
    "openrouter": "https://openrouter.ai",
    "gemini": "https://aistudio.google.com",
    "groq": "https://console.groq.com",
    "zai": "https://z.ai",
    "cloudflare": "https://dash.cloudflare.com",
}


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
    if kind != free.FREE_MOVED:
        return False
    line = move_line(fragment)
    if line:
        notice(line)
    return True


def state_line(item: free.SourceState) -> str:
    """One source and its state, such as "Groq (openai/gpt-oss-120b): resting until 03:00"."""
    states = {
        "ready": t("ready"),
        "resting": t("resting"),
        "no key": t("no key"),
        "not agreed": t("not agreed"),
        "not available": t("not available"),
    }
    text = states.get(item.state, item.state)
    if item.state == "resting" and item.back_at is not None:
        text = f"{text} {t('until {time}', time=free.local_time(item.back_at))}"
    return t("{label} ({model}): {state}", label=item.label, model=item.model, state=text)


def summary(items: List[free.SourceState]) -> str:
    """Which free source works now, or when the first one comes back."""
    for item in items:
        if item.state == "ready":
            return t("{label} works now", label=item.label)
    resting = [item for item in items if item.state == "resting" and item.back_at is not None]
    if resting:
        first = min(resting, key=lambda item: item.back_at or 0.0)
        return t(
            "all rest; {label} comes back at {time}",
            label=first.label,
            time=free.local_time(first.back_at or 0.0),
        )
    return t("no free source is ready")


def usable(items: List[free.SourceState]) -> bool:
    """Whether some free source can answer now or after a wait."""
    return any(item.state in ("ready", "resting") for item in items)


def setup_lines(items: List[free.SourceState]) -> List[str]:
    """Two plain lines for a source without a key; one for a key that is not agreed yet."""
    lines: List[str] = []
    for item in items:
        if item.state == "no key":
            lines.append(
                t(
                    "{label} needs a key. Get one on its site: {site}",
                    label=item.label,
                    site=SITES.get(item.provider, ""),
                )
            )
            lines.append(
                t(
                    "Then type /login. It asks for the key hidden, and asks once whether it may be used for free work."
                )
            )
        elif item.state == "not agreed":
            lines.append(
                t(
                    "{label} has a key, but is not used for free work yet. /login asks whether it may be.",
                    label=item.label,
                )
            )
    # A source with several models is named once.
    return list(dict.fromkeys(lines))
