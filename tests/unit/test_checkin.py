# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Check-ins: a daily or weekly page made from the records, with no model and nothing sent."""

import sqlite3
import time
from datetime import datetime

import pytest

from anka.cli import checkin, standing
from anka.cli.standing import Runner
from anka.kernel.store import TaskStore
from anka.workspace import config_root


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    return root


def _finish(store, root, description, status, ago=60.0):
    task = store.submit(root, description, 2.0)
    store.claim_next(root, "worker-1")
    store.finish(task.id, "worker-1", status, None, {"validation": "not_run", "files": []})
    db = sqlite3.connect(config_root() / "tasks.db")
    db.execute("UPDATE tasks SET finished_at = ? WHERE id = ?", (time.time() - ago, task.id))
    db.commit()
    db.close()
    return task.id


def _runner(tmp_path, clock, *, tell, ask=None):
    paths = {"orders": tmp_path / "standing.json", "log": tmp_path / "standing.log"}

    def refuse(*args):
        raise AssertionError("a check-in must not ask a model")

    return Runner(
        paths,
        ask=ask or refuse,
        command=lambda folder, text: (0, ""),
        look=lambda order, folder: lambda: ("k", "news"),
        trusted=lambda folder: True,
        tell=tell,
        clock=clock,
    )


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def test_an_empty_day_says_so_and_creates_no_database(project):
    text = checkin.page(project, "day", time.time())
    assert text.splitlines()[0] == "Daily check-in"
    assert "Nothing finished or waiting for you since" in text
    assert not (config_root() / "tasks.db").exists()


def test_a_day_counts_only_what_ended_in_the_last_day(project):
    store = TaskStore()
    _finish(store, project, "Old work", "succeeded", ago=2 * 86400)
    _finish(store, project, "New work", "succeeded", ago=60)
    text = checkin.page(project, "day", time.time())
    assert "New work" in text
    assert "Old work" not in text
    week = checkin.page(project, "week", time.time())
    assert "Old work" in week and "Weekly check-in" in week.splitlines()[0]


def test_an_unknown_period_is_refused(project):
    with pytest.raises(ValueError):
        checkin.page(project, "month", time.time())


def test_a_page_is_cut_to_a_fixed_size(project, monkeypatch):
    monkeypatch.setattr(checkin.away, "lines", lambda found, since: ["x" * 500] * 20)
    assert len(checkin.page(project, "day", time.time())) <= checkin.MAX_CHARS


def test_make_takes_a_check_in_and_no_request(project):
    order = standing.make(project, checkin="day", at="18:00")
    assert order.kind == "checkin" and order.text == "day"
    assert order.rule == "18:00" and order.request == ""


@pytest.mark.parametrize(
    "options",
    [
        {"checkin": "day", "at": "18:00", "request": "do it"},
        {"checkin": "day", "at": "18:00", "run": "make"},
        {"checkin": "day", "at": "18:00", "when": "pr 12", "request": "look"},
        {"checkin": "month", "at": "18:00"},
    ],
)
def test_a_check_in_refuses_a_request_a_command_or_another_period(project, options):
    with pytest.raises(ValueError):
        standing.make(project, **options)


def test_console_words_make_a_check_in_for_each_day_or_week(project):
    order = standing.from_words("at 18:00 daily checkin day", project)
    assert (order.kind, order.text, order.rule) == (
        "checkin",
        "day",
        "mon,tue,wed,thu,fri,sat,sun 18:00",
    )
    weekly = standing.from_words("at 09:00 mon checkin week", project)
    assert (weekly.kind, weekly.text) == ("checkin", "week")
    assert "check-in week" in standing.plain(weekly)


def test_a_due_check_in_tells_the_page_and_calls_no_model(project, tmp_path):
    told = []
    clock = Clock(datetime(2026, 5, 4, 18, 0).timestamp())
    orders = standing.load(tmp_path / "standing.json")
    order = standing.make(project, checkin="day", at="18:00", now=clock.now - 3600)
    order.id = 1
    orders.append(order)
    standing.save(tmp_path / "standing.json", orders)
    runner = _runner(tmp_path, clock, tell=told.append)
    runner.tick()
    assert len(told) == 1 and told[0].startswith("Daily check-in")
    assert standing.load(tmp_path / "standing.json")[0].failures == 0


def test_a_broken_period_in_the_file_is_counted_and_told_not(project, tmp_path):
    told = []
    clock = Clock(datetime(2026, 5, 4, 18, 0).timestamp())
    orders = [
        standing.Order(
            1,
            str(project),
            "checkin",
            "month",
            rule="mon,tue,wed,thu,fri,sat,sun 18:00",
            next_at=clock.now - 1,
        )
    ]
    standing.save(tmp_path / "standing.json", orders)
    runner = _runner(tmp_path, clock, tell=told.append)
    runner.tick()
    assert told == []
    log = (tmp_path / "standing.log").read_text(encoding="utf-8")
    assert "The check-in failed" in log
    assert standing.load(tmp_path / "standing.json")[0].failures == 1


def test_a_check_in_waits_for_trust_like_any_order(project, tmp_path):
    told = []
    clock = Clock(datetime(2026, 5, 4, 18, 0).timestamp())
    orders = [
        standing.Order(
            1,
            str(project),
            "checkin",
            "day",
            rule="mon,tue,wed,thu,fri,sat,sun 18:00",
            next_at=clock.now - 1,
        )
    ]
    standing.save(tmp_path / "standing.json", orders)
    paths = {"orders": tmp_path / "standing.json", "log": tmp_path / "standing.log"}
    runner = Runner(
        paths,
        ask=lambda *args: pytest.fail("no model"),
        command=lambda folder, text: (0, ""),
        look=lambda order, folder: lambda: ("k", "news"),
        trusted=lambda folder: False,
        tell=told.append,
        clock=clock,
    )
    runner.tick()
    assert len(told) == 1 and "not approved" in told[0]
    assert "The check-in was made." not in (tmp_path / "standing.log").read_text(encoding="utf-8")


def test_every_example_for_the_check_in_is_a_valid_answer():
    """The examples teach the model the answer shape: each one must be valid JSON the console takes."""
    import json
    import re

    from anka.cli import route

    lines = [line for line in route.ASK_ALWAYS.splitlines() if "-> {" in line]
    checkins = [line for line in lines if '"checkin ' in line]
    assert len(checkins) >= 4  # English and Turkish examples for both periods
    assert any("hafta içi" in line for line in checkins)  # Turkish: working days
    for line in lines:
        answer = json.loads(line.split("-> ", 1)[1])
        assert re.fullmatch(r"\d\d:\d\d", answer["time"]), line
        assert answer["days"] in {
            "daily",
            "mon-fri",
            "sat,sun",
            "mon",
            "tue",
            "wed",
            "thu",
            "fri",
            "sat",
            "sun",
        }, line
        assert answer["work"], line
