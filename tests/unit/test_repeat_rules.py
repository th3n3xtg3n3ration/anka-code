# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A repeated task pauses after three failures in a row, with one notice, and leaves out the
dates the user names; it starts again when the user says so."""

import datetime
import sqlite3

import pytest
from typer.testing import CliRunner

from anka.cli import plain_words
from anka.cli.main import app
from anka.kernel.store import FAILED, SUCCEEDED, TaskStore


def due(store, schedule_id):
    """Make the schedule due now, as if its time had come."""
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE schedules SET next_at = 0 WHERE id = ?", (schedule_id,))


def run_once(store, root, schedule_id, status):
    """Queue what is due, run it as a worker would, and return the notice if it was paused now."""
    due(store, schedule_id)
    store.queue_due(root)
    task = store.claim_next(root, "worker-1")
    if task is None:
        return "nothing queued"
    store.finish(task.id, "worker-1", status, None if status == SUCCEEDED else "boom")
    return store.pause_failing(task.id) if status == FAILED else None


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "home"))
    return TaskStore(tmp_path / "tasks.db")


def test_three_failures_in_a_row_pause_it_with_one_notice(store, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    plan = store.repeat(root, "check the build", "1d")
    assert run_once(store, root, plan.id, FAILED) is None
    assert run_once(store, root, plan.id, FAILED) is None
    notice = run_once(store, root, plan.id, FAILED)
    assert notice and plan.id in notice and "anka queue resume" in notice
    assert store.schedules(root)[0].paused is True
    assert (
        run_once(store, root, plan.id, FAILED) == "nothing queued"
    )  # Paused: nothing, no second notice.


def test_a_paused_schedule_queues_nothing_until_resumed(store, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    plan = store.repeat(root, "check the build", "1d")
    for _ in range(3):
        run_once(store, root, plan.id, FAILED)
    before = store.counts(root)
    due(store, plan.id)
    store.queue_due(root)
    assert store.counts(root) == before
    assert store.resume_schedule(plan.id) is True
    assert store.schedules(root)[0].paused is False
    assert run_once(store, root, plan.id, SUCCEEDED) is None


def test_a_success_in_between_starts_the_count_again(store, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    plan = store.repeat(root, "check the build", "1d")
    assert run_once(store, root, plan.id, FAILED) is None
    assert run_once(store, root, plan.id, FAILED) is None
    assert run_once(store, root, plan.id, SUCCEEDED) is None
    assert run_once(store, root, plan.id, FAILED) is None
    assert store.schedules(root)[0].paused is False


def test_a_date_named_by_the_user_is_left_out(store, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    today = datetime.date.today().isoformat()
    skipped = store.repeat(root, "check the build", "1d")
    store.skip_dates(skipped.id, [today])
    due(store, skipped.id)
    store.queue_due(root)
    assert store.counts(root).get("queued", 0) == 0  # Today is named: nothing is queued.
    other = store.repeat(root, "tidy the notes", "1d")
    tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
    store.skip_dates(other.id, [tomorrow])
    due(store, other.id)
    store.queue_due(root)
    assert store.counts(root).get("queued", 0) == 1  # Today is not named: it is queued.


def test_a_bad_date_or_an_unknown_schedule_is_refused(store, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    plan = store.repeat(root, "check the build", "1d")
    with pytest.raises(ValueError):
        store.skip_dates(plan.id, ["31.12.2026"])
    with pytest.raises(KeyError):
        store.skip_dates("every-nothere", ["2026-12-31"])
    assert store.resume_schedule("every-nothere") is False


def test_an_old_database_gets_the_new_columns(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "home"))
    path = tmp_path / "old.db"
    TaskStore(path)
    with sqlite3.connect(path) as db:
        try:
            db.execute("ALTER TABLE schedules DROP COLUMN paused")
            db.execute("ALTER TABLE schedules DROP COLUMN skip")
        except sqlite3.OperationalError:
            pytest.skip("this SQLite cannot drop a column")
    TaskStore(path)
    with sqlite3.connect(path) as db:
        names = {row[1] for row in db.execute("PRAGMA table_info(schedules)")}
    assert {"paused", "skip"} <= names


def test_the_command_line_skips_and_resumes(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "home"))
    root = tmp_path / "project"
    root.mkdir()
    plan = TaskStore().repeat(root, "check the build", "1d")
    cli = CliRunner()
    done = cli.invoke(app, ["queue", "skip", plan.id, "2026-12-31"])
    assert done.exit_code == 0 and "2026-12-31" in done.output
    bad = cli.invoke(app, ["queue", "skip", plan.id, "soon"])
    assert bad.exit_code != 0
    assert cli.invoke(app, ["queue", "resume", plan.id]).exit_code == 0


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("skip 2026-12-31 for every-1a2b3c4d", ("queue_skip", "every-1a2b3c4d 2026-12-31")),
        (
            "skip 2026-12-31, 2027-01-01 of every-1a2b3c4d",
            ("queue_skip", "every-1a2b3c4d 2026-12-31 2027-01-01"),
        ),
        (
            "every-1a2b3c4d için 2026-12-31 tarihini atla",
            ("queue_skip", "every-1a2b3c4d 2026-12-31"),
        ),
        ("resume every-1a2b3c4d", ("queue_resume", "every-1a2b3c4d")),
        ("every-1a2b3c4d yeniden başlat", ("queue_resume", "every-1a2b3c4d")),
    ],
)
def test_a_sentence_about_a_repeated_task(text, expected):
    assert plain_words.pick(text) == expected


def test_a_near_miss_is_a_normal_request():
    assert plain_words.pick("skip the tests") is None
    assert plain_words.pick("resume my work") is None


def test_a_cancelled_task_breaks_the_streak(store, tmp_path):
    from anka.kernel.store import CANCELLED

    root = tmp_path / "project"
    root.mkdir()
    plan = store.repeat(root, "check the build", "1d")
    assert run_once(store, root, plan.id, FAILED) is None
    assert run_once(store, root, plan.id, FAILED) is None
    due(store, plan.id)
    store.queue_due(root)
    task = store.claim_next(root, "worker-1")
    store.finish(task.id, "worker-1", CANCELLED, "stopped by the user")
    assert store.pause_failing(task.id) is None
    assert run_once(store, root, plan.id, FAILED) is None
    assert store.schedules(root)[0].paused is False


def test_the_notice_is_given_once_for_the_same_task(store, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    plan = store.repeat(root, "check the build", "1d")
    for _ in range(2):
        assert run_once(store, root, plan.id, FAILED) is None
    due(store, plan.id)
    store.queue_due(root)
    task = store.claim_next(root, "worker-1")
    store.finish(task.id, "worker-1", FAILED, "boom")
    first = store.pause_failing(task.id)
    assert first and plan.id in first
    assert store.pause_failing(task.id) is None


def test_the_pause_notice_is_given_once_when_taken(store, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    plan = store.repeat(root, "check the build", "1d")
    for _ in range(2):
        run_once(store, root, plan.id, FAILED)
    assert store.take_notices(root) == []
    run_once(store, root, plan.id, FAILED)  # Paused now.
    notices = store.take_notices(root)
    assert len(notices) == 1 and plan.id in notices[0]
    assert store.take_notices(root) == []  # Given once: the next start shows nothing.
