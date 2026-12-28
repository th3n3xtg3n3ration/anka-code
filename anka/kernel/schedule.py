# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""When a repeated task is due.

A rule is a time span (30m, 2h), a clock time with days (03:00, "mon-fri 09:00"), a plain sentence
of time (every weekday at 9, every 2 hours between 9 and 18, first day of every month at 08:30, or
the Turkish forms of these), or a five-field cron line. Any rule may end with a time zone
("in Europe/Istanbul"); without one, the times are the computer's own. A time that does not exist
(clocks jump forward) runs once, at the jump; a time that happens twice (clocks go back) runs once,
at its first happening.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import FrozenSet, List, Optional, Tuple

from anka.cli.language import t

UNITS = {"m": 60, "h": 3600, "d": 86_400, "w": 604_800}
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
USAGE = 'Use a time span such as 30m, 6h, or 1d, or a time such as 03:00 or "mon,fri 03:00"'
SPAN_WORDS = {
    "m": "m", "min": "m", "minute": "m", "minutes": "m", "dk": "m", "dakika": "m",
    "h": "h", "hour": "h", "hours": "h", "saat": "h",
    "d": "d", "day": "d", "days": "d", "gün": "d", "gun": "d",
    "w": "w", "week": "w", "weeks": "w", "hafta": "w",
}  # fmt: skip
# Python's weekday numbers: Monday is 0.
_DAY_NAMES = {
    "mon": 0, "monday": 0, "pazartesi": 0,
    "tue": 1, "tues": 1, "tuesday": 1, "salı": 1, "sali": 1,
    "wed": 2, "wednesday": 2, "çarşamba": 2, "carsamba": 2,
    "thu": 3, "thur": 3, "thurs": 3, "thursday": 3, "perşembe": 3, "persembe": 3,
    "fri": 4, "friday": 4, "cuma": 4,
    "sat": 5, "saturday": 5, "cumartesi": 5,
    "sun": 6, "sunday": 6, "pazar": 6,
}  # fmt: skip
_CRON_FIELD = re.compile(r"[\d*/,\-]+")
_ZONE = re.compile(
    r"\s(?:in|tz|@)\s+([A-Za-z][A-Za-z_]*(?:/[A-Za-z0-9_+\-]+)+|UTC)$", re.IGNORECASE
)
_WINDOW = re.compile(
    r"(?:every |her )?(\d{1,2}) (?:hours?|saatte bir) (?:between |from )?(\d{1,2})(?::\d{2})?"
    r"(?: and | to | - | ile |-)(\d{1,2})(?::\d{2})?(?: arası(?:nda)?)?"
)
_CLOCK = re.compile(
    r"(?:(?:every|her) )?(?P<before>[^\d]*?)\s*(?:at |saat )?(?P<hour>\d{1,2})"
    r"(?::(?P<minute>\d{2}))?\s*(?P<ampm>am|pm)?\s*(?P<after>[^\d]*)$"
)


@dataclass(frozen=True)
class Calendar:
    """The wall-clock times of a rule: the minutes and hours that run, on which days."""

    minutes: FrozenSet[int]
    hours: FrozenSet[int]
    days_of_month: Optional[FrozenSet[int]]  # None: any day of the month.
    weekdays: Optional[FrozenSet[int]]  # Python weekdays, Monday 0; None: any day of the week.
    months: Optional[FrozenSet[int]] = None  # None: every month.
    zone: str = ""  # Empty: the computer's own time.
    cron: bool = False  # Cron joins day of month and weekday with "or" when both are set.

    def day_matches(self, day) -> bool:
        if self.months is not None and day.month not in self.months:
            return False
        dom = self.days_of_month is None or day.day in self.days_of_month
        dow = self.weekdays is None or day.weekday() in self.weekdays
        if self.cron and self.days_of_month is not None and self.weekdays is not None:
            return dom or dow
        return dom and dow


def zone_data(name: str):
    """The zone data for a name, or None for the computer's own time; a clear message when it is missing."""
    if not name:
        return None
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        raise ValueError(
            t(
                "The time zone {zone} has no zone data on this computer. On Windows the zone "
                "data comes with the Python tzdata package; install it, or use a rule without a zone.",
                zone=name,
            )
        ) from None
    except (ValueError, OSError):
        raise ValueError(
            t("{zone} is not a known time zone, such as Europe/Istanbul", zone=name)
        ) from None


def _split_zone(text: str) -> Tuple[str, str]:
    match = _ZONE.search(text)
    if not match:
        return text, ""
    return text[: match.start()], match[1]


def _numbers(part: str, low: int, high: int) -> List[int]:
    """One cron field part: 5, 1-5, */15, 9-17/2 or *."""
    base, slash, step_text = part.partition("/")
    step = int(step_text) if slash else 1
    if step < 1:
        raise ValueError(t(USAGE))
    if base == "*":
        first, last = low, high
    elif "-" in base:
        first_text, _, last_text = base.partition("-")
        first, last = int(first_text), int(last_text)
    else:
        first = int(base)
        last = high if slash else first
    if not (low <= first <= high and low <= last <= high and first <= last):
        raise ValueError(t(USAGE))
    return list(range(first, last + 1, step))


def _cron(text: str, zone: str) -> Calendar:
    minute, hour, dom, month, dow = text.split()
    minutes = frozenset(v for p in minute.split(",") for v in _numbers(p, 0, 59))
    hours = frozenset(v for p in hour.split(",") for v in _numbers(p, 0, 23))
    days = None if dom == "*" else frozenset(v for p in dom.split(",") for v in _numbers(p, 1, 31))
    months = (
        None if month == "*" else frozenset(v for p in month.split(",") for v in _numbers(p, 1, 12))
    )
    if dow == "*":
        weekdays = None
    else:  # Cron counts Sunday as 0 or 7 and Monday as 1.
        weekdays = frozenset((v - 1) % 7 for p in dow.split(",") for v in _numbers(p, 0, 7))
    return Calendar(minutes, hours, days, weekdays, months, zone, cron=True)


def _day_set(words: str) -> Optional[FrozenSet[int]]:
    """The weekdays of a phrase: day, weekdays, weekend, names, ranges such as mon-fri; None for every day."""
    phrase = re.sub(r"\s+(?:and|ve)\s+", ",", " ".join(words.split()))
    phrase = re.sub(r"\s*,\s*", ",", phrase).strip(" ,")
    if phrase in (
        "",
        "day",
        "days",
        "daily",
        "every day",
        "everyday",
        "gün",
        "her gün",
        "günlük",
        "gunluk",
        "her gun",
    ):
        return None
    if phrase in (
        "weekday",
        "weekdays",
        "hafta içi",
        "hafta ici",
        "her hafta içi",
        "her hafta ici",
    ):
        return frozenset(range(5))
    if phrase in ("weekend", "weekends", "hafta sonu", "her hafta sonu"):
        return frozenset((5, 6))
    chosen = set()
    for part in phrase.split(","):
        part = part.strip()
        if not part:
            continue
        start, dash, end = part.partition("-")
        if start.strip() not in _DAY_NAMES or (dash and end.strip() not in _DAY_NAMES):
            raise ValueError(t(USAGE))
        first = _DAY_NAMES[start.strip()]
        last = _DAY_NAMES[end.strip()] if dash else first
        index = first
        while True:  # A range that wraps the week, such as sat-mon, counts on.
            chosen.add(index)
            if index == last:
                break
            index = (index + 1) % 7
    return frozenset(chosen)


def _month_day(words: str) -> Optional[FrozenSet[int]]:
    """A day of every month: the first day, or a number such as 15 or the 15th; None when not a month phrase."""
    if re.fullmatch(
        r"(?:first day of (?:every |each )?month|first of (?:every |each )?month|monthly on the first|her ayın ilk günü|ayın ilk günü)",
        words,
    ):
        return frozenset({1})
    match = re.fullmatch(
        r"(?:monthly on the |every month on the |(?:each|every) month on |her ayın |ayın )(\d{1,2})(?:st|nd|rd|th|'?\w*)?(?: of (?:every |each )?month)?",
        words,
    )
    if match:
        day = int(match[1])
        if 1 <= day <= 31:
            return frozenset({day})
        raise ValueError(t(USAGE))
    return None


def _clock(text: str, zone: str) -> Calendar:
    """A clock time with its days: 03:00, mon,fri 03:00, every weekday at 9, her ayın ilk günü 08:30."""
    match = _CLOCK.fullmatch(text)
    if match is None:
        raise ValueError(t(USAGE))
    hour = int(match["hour"])
    minute = int(match["minute"] or 0)
    if match["ampm"]:
        if not 1 <= hour <= 12:
            raise ValueError(t(USAGE))
        hour = hour % 12 + (12 if match["ampm"] == "pm" else 0)
    if hour > 23 or minute > 59:
        raise ValueError(t(USAGE))
    before = match["before"].strip(" ,")
    after = (match["after"] or "").strip(" ,")
    if before and after:
        raise ValueError(t(USAGE))
    phrase = before or after
    month_days = _month_day(phrase) if phrase else None
    if month_days is not None:
        return Calendar(frozenset({minute}), frozenset({hour}), month_days, None, None, zone)
    weekdays = _day_set(phrase)
    return Calendar(frozenset({minute}), frozenset({hour}), None, weekdays, None, zone)


def _window(match, zone: str, every: int) -> Calendar:
    first, last = int(match[2]), int(match[3])
    if not (0 <= first <= 23 and 0 <= last <= 23 and first <= last) or every < 1:
        raise ValueError(t(USAGE))
    return Calendar(
        frozenset({0}), frozenset(range(first, last + 1, every)), None, None, None, zone
    )


def parse_rule(rule: str):
    """A rule as a Calendar, or the seconds of a time span (an int); a ValueError says what is wrong."""
    text = " ".join(rule.split())
    body, zone_name = _split_zone(text)
    zone = "UTC" if zone_name.upper() == "UTC" else zone_name
    if zone:
        zone_data(zone)  # Checks the name and the zone data now, not when the time comes.
    # A leading "every", "at", "her" or "saat" is only a word of the sentence.
    lowered = re.sub(r"^(?:every|at|her|saat)\s+", "", body.strip().lower())
    if not lowered:
        raise ValueError(t(USAGE))
    cron = lowered[len("cron ") :] if lowered.startswith("cron ") else lowered
    if len(cron.split()) == 5 and all(_CRON_FIELD.fullmatch(f) for f in cron.split()):
        return _cron(cron, zone)
    window = _WINDOW.fullmatch(lowered)
    if window:
        return _window(window, zone, int(window[1]))
    span = re.fullmatch(r"(\d{1,4})\s?([a-zçğıöşü]+)", lowered)
    if span and span[2] in SPAN_WORDS:
        seconds = int(span[1]) * UNITS[SPAN_WORDS[span[2]]]
        if seconds < 300:
            raise ValueError(t("The shortest time span is 5m"))
        if zone:
            raise ValueError(t(USAGE))
        return seconds
    return _clock(lowered, zone)


def _next_on(calendar: Calendar, now: float, count: int) -> List[float]:
    zone = zone_data(calendar.zone)
    today = datetime.fromtimestamp(now, zone).date()
    found: List[float] = []
    day = today
    for _ in range(366 * 8):  # Eight years: enough for a 29 February rule.
        if calendar.day_matches(day):
            for hour in sorted(calendar.hours):
                for minute in sorted(calendar.minutes):
                    # fold=0 is the earlier of two equal times, and the time that does not
                    # exist runs at the moment the clock jumps: each runs once.
                    moment = datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone)
                    stamp = moment.timestamp()
                    if stamp > now and (not found or stamp > found[-1]):
                        found.append(stamp)
                        if len(found) == count:
                            return found
        day += timedelta(days=1)
    raise ValueError(t(USAGE))


def upcoming(rule: str, now: float, count: int = 3) -> List[float]:
    """The next times a rule applies after ``now``, up to ``count`` of them."""
    parsed = parse_rule(rule)
    if isinstance(parsed, int):
        return [now + parsed * (index + 1) for index in range(count)]
    return _next_on(parsed, now, count)


def next_time(rule: str, now: float) -> float:
    """Return when a rule applies next after ``now``; a ValueError explains a wrong one."""
    return upcoming(rule, now, 1)[0]


def zone_of(rule: str) -> str:
    """The time zone a rule names, or an empty text for the computer's own time."""
    zone = _split_zone(" ".join(rule.split()))[1]
    return "UTC" if zone.upper() == "UTC" else zone
