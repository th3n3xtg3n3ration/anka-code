# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Times as a person says them, cron lines, time zones and clock changes, with no model and no clock."""

from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfoNotFoundError

import pytest

from anka.cli import standing
from anka.kernel import schedule
from anka.kernel.schedule import next_time, upcoming

NOON = datetime(2026, 3, 4, 12, 0).timestamp()  # A Wednesday, in the computer's time.


def _has_zone_data():
    from zoneinfo import ZoneInfo

    try:
        return bool(ZoneInfo("Europe/Istanbul"))
    except ZoneInfoNotFoundError:
        return False


# Windows without the tzdata package has none; what Anka says then is tested below everywhere.
needs_zones = pytest.mark.skipif(not _has_zone_data(), reason="no zone data on this computer")


def local(stamps, zone=None):
    from zoneinfo import ZoneInfo

    tz = ZoneInfo(zone) if zone else None
    return [datetime.fromtimestamp(s, tz).strftime("%a %Y-%m-%d %H:%M") for s in stamps]


@pytest.mark.parametrize(
    "rule, expected",
    [
        (
            "every weekday at 9",
            ["Thu 2026-03-05 09:00", "Fri 2026-03-06 09:00", "Mon 2026-03-09 09:00"],
        ),
        (
            "every monday and friday at 9:30",
            ["Fri 2026-03-06 09:30", "Mon 2026-03-09 09:30", "Fri 2026-03-13 09:30"],
        ),
        (
            "pazartesi ve cuma 10:00",
            ["Fri 2026-03-06 10:00", "Mon 2026-03-09 10:00", "Fri 2026-03-13 10:00"],
        ),
        (
            "every weekend at 8am",
            ["Sat 2026-03-07 08:00", "Sun 2026-03-08 08:00", "Sat 2026-03-14 08:00"],
        ),
        (
            "her ayın ilk günü 08:30",
            ["Wed 2026-04-01 08:30", "Fri 2026-05-01 08:30", "Mon 2026-06-01 08:30"],
        ),
        (
            "first day of every month at 08:30",
            ["Wed 2026-04-01 08:30", "Fri 2026-05-01 08:30", "Mon 2026-06-01 08:30"],
        ),
        (
            "every 2 hours between 9 and 18",
            ["Wed 2026-03-04 13:00", "Wed 2026-03-04 15:00", "Wed 2026-03-04 17:00"],
        ),
        (
            "her 2 saatte bir 9 ile 18 arası",
            ["Wed 2026-03-04 13:00", "Wed 2026-03-04 15:00", "Wed 2026-03-04 17:00"],
        ),
        ("30 8 * * 1-5", ["Thu 2026-03-05 08:30", "Fri 2026-03-06 08:30", "Mon 2026-03-09 08:30"]),
        ("*/30 9 * * *", ["Thu 2026-03-05 09:00", "Thu 2026-03-05 09:30", "Fri 2026-03-06 09:00"]),
        # Day of month and weekday both set: either one matches, as in cron.
        ("0 9 1 * 1", ["Mon 2026-03-09 09:00", "Mon 2026-03-16 09:00", "Mon 2026-03-23 09:00"]),
        ("0 9 * * 7", ["Sun 2026-03-08 09:00", "Sun 2026-03-15 09:00", "Sun 2026-03-22 09:00"]),
    ],
)
def test_person_and_cron_rules_give_their_next_times(rule, expected):
    assert local(upcoming(rule, NOON, 3)) == expected


def test_a_span_gives_the_next_three_times():
    assert upcoming("2h", NOON, 3) == [NOON + 7200, NOON + 14400, NOON + 21600]
    assert next_time("mon,fri 03:00", NOON) == upcoming("mon,fri 03:00", NOON)[0]


@pytest.mark.parametrize(
    "rule",
    [
        "every day",
        "someday 03:00",
        "25:00",
        "12:60",
        "0 9 * *",
        "61 9 * * *",
        "2 hours between 18 and 9",
        "every 0 hours between 9 and 18",
        "every weekend",
    ],
)
def test_wrong_rules_are_explained_with_the_usage(rule):
    with pytest.raises(ValueError, match="time"):
        next_time(rule, NOON)


@needs_zones
def test_a_zone_is_used_for_the_wall_clock_time():
    # 09:00 in Istanbul (UTC+3, no summer time) is 06:00 UTC.
    [stamp] = upcoming("every day at 9 in Europe/Istanbul", NOON, 1)
    assert stamp == datetime(2026, 3, 5, 6, 0, tzinfo=timezone.utc).timestamp()
    assert schedule.zone_of("every day at 9 in Europe/Istanbul") == "Europe/Istanbul"
    assert schedule.zone_of("every day at 9") == ""


def test_an_unknown_zone_is_named():
    with pytest.raises(ValueError, match="Mars/Base"):
        next_time("every day at 9 in Mars/Base", NOON)


def test_a_missing_zone_data_says_so_clearly(monkeypatch):
    def missing(name):
        raise ZoneInfoNotFoundError(name)

    import zoneinfo

    monkeypatch.setattr(zoneinfo, "ZoneInfo", missing)
    with pytest.raises(ValueError, match="zone data on this computer"):
        next_time("30 8 * * 1-5 in Europe/Istanbul", NOON)


@needs_zones
def test_a_time_that_does_not_exist_runs_once_right_after_the_jump():
    # New York's clocks jump from 02:00 to 03:00 on 8 March 2026.
    stamps = upcoming(
        "every day at 2:30 in America/New_York", datetime(2026, 3, 7, 12, 0).timestamp(), 3
    )
    jump = datetime(2026, 3, 8, 7, 0, tzinfo=timezone.utc).timestamp()
    assert jump <= stamps[0] < jump + 3600
    assert local(stamps, "America/New_York") == [
        "Sun 2026-03-08 03:30",
        "Mon 2026-03-09 02:30",
        "Tue 2026-03-10 02:30",
    ]


@needs_zones
def test_a_time_that_happens_twice_runs_once():
    # New York's clocks go back from 02:00 to 01:00 on 1 November 2026: 01:30 happens twice.
    stamps = upcoming(
        "every day at 1:30 in America/New_York", datetime(2026, 10, 31, 12, 0).timestamp(), 3
    )
    assert local(stamps, "America/New_York") == [
        "Sun 2026-11-01 01:30",
        "Mon 2026-11-02 01:30",
        "Tue 2026-11-03 01:30",
    ]
    assert stamps[0] == datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc).timestamp()


@needs_zones
def test_console_words_take_the_longest_time_and_keep_the_request(tmp_path: Path):
    order = standing.from_words("every weekday at 9 in Europe/Istanbul run the tests", tmp_path)
    assert (order.kind, order.text, order.rule) == (
        "request",
        "run the tests",
        "weekday at 9 in Europe/Istanbul",
    )
    run = standing.from_words("every 2 hours between 9 and 18 !pytest -q", tmp_path)
    assert (run.kind, run.text, run.rule) == ("run", "pytest -q", "2 hours between 9 and 18")
    cron = standing.from_words("30 8 * * 1-5 in Europe/Istanbul tidy the notes", tmp_path)
    assert (cron.kind, cron.text) == ("request", "tidy the notes")
    assert standing.next_runs(cron, NOON, 3)[0].startswith("Thu 2026-03-05 08:30")
    with pytest.raises(ValueError):
        standing.from_words("every weekday at 9", tmp_path)
