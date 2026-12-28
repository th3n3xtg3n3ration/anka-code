# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`/when reviews`: each new pull request head is reviewed once, with a stand-in gh, and posts nothing."""

import asyncio
import json
import shutil

import pytest

from anka.cli import plain_words, pr_review_watch, when
from anka.cli.pr_review_watch import PullWatch
from tests.unit.test_console import console_shell  # noqa: F401


@pytest.fixture
def home(tmp_path, monkeypatch):
    base = tmp_path / "home"
    base.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(base))
    return base


def test_reviews_is_a_watch_kind_without_a_request():
    spec = when.parse("reviews", tmp_path_root())
    assert spec.kind == "reviews" and spec.label == "reviews"
    with pytest.raises(ValueError):
        when.parse("reviews -> summarise", tmp_path_root())


def tmp_path_root():
    from pathlib import Path

    return Path(".")


def test_the_list_comes_from_gh_and_junk_is_left_out():
    def run(arguments, root):
        assert arguments[:3] == ["gh", "pr", "list"]
        return json.dumps([{"number": 7, "headRefOid": "abc"}, {"number": "x"}, "bad"])

    assert pr_review_watch.pulls_now(tmp_path_root(), run) == [("7", "abc")]


def test_the_first_look_is_a_baseline_and_only_new_heads_are_reviewed():
    watch = PullWatch(per_day=5, clock=lambda: 0.0)
    assert watch.pending([("1", "a")]) == []  # Open before the watch began: not reviewed.
    assert watch.pending([("1", "a"), ("2", "b")]) == [("2", "b")]
    watch.done("2", "b")
    assert watch.pending([("1", "a"), ("2", "b")]) == []
    assert watch.pending([("1", "a"), ("2", "c")]) == [("2", "c")]  # A new commit is a new review.


def test_the_daily_limit_counts_and_starts_again_the_next_day():
    now = {"at": 1_700_000_000.0}
    watch = PullWatch(per_day=1, clock=lambda: now["at"])
    assert watch.allowed()
    watch.done("1", "a")
    assert not watch.allowed()
    now["at"] += 24 * 3600
    assert watch.allowed()


def test_drive_reviews_each_new_head_once_and_stops_at_the_limit(home):
    watch = PullWatch(per_day=1, clock=lambda: 0.0)
    looks = [[("1", "a")], [("1", "a"), ("2", "b"), ("3", "c")]]
    reviewed, told, sleeps = [], [], []

    async def review(number, head):
        reviewed.append((number, head))
        return "0 findings"

    async def sleep(_seconds):
        sleeps.append(_seconds)
        if len(sleeps) >= 4:  # Four looks is enough for the test; then the watch ends.
            watch.stop("done for the test")
        return None

    def look():
        return looks.pop(0) if len(looks) > 1 else looks[0]

    asyncio.run(
        pr_review_watch.drive(
            watch, look, review, lambda: False, told.append, sleep=sleep, seconds=0
        )
    )
    assert reviewed == [("2", "b")]  # The limit is one; the third waits for the next day.
    assert any("daily limit" in line for line in told)


def test_a_failed_review_is_said_and_not_repeated(home):
    watch = PullWatch(per_day=5, clock=lambda: 0.0)
    told, calls, sleeps = [], [], []
    looks = [[("1", "a")], [("1", "a"), ("2", "b")]]

    async def review(number, head):
        calls.append(number)
        raise RuntimeError("no network")

    async def sleep(_seconds):
        sleeps.append(_seconds)
        if len(sleeps) >= 4:
            watch.stop("done")
        return None

    def look():
        return looks.pop(0) if len(looks) > 1 else looks[0]

    asyncio.run(
        pr_review_watch.drive(
            watch, look, review, lambda: False, told.append, sleep=sleep, seconds=0
        )
    )
    assert calls == ["2"]
    assert any("did not run" in line for line in told)


def test_a_review_is_kept_for_anka_away_and_not_posted(home, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    pr_review_watch.record(root, "7", "abcdef1234", "2 findings; nothing was posted to GitHub")
    kept = pr_review_watch.recorded(root)
    assert kept[0]["number"] == "7" and kept[0]["head"] == "abcdef1234"
    from anka.cli import away

    found = away.gather(root, None, talks=False)
    texts = [entry["text"] for entry in found[away.FINISHED]]
    assert any("pull request 7" in text and "nothing was posted" in text for text in texts)


@pytest.mark.parametrize(
    "sentence",
    [
        "Yeni açılan pull request'leri kendin incele",
        "yeni pull request'leri kendin incele",
        "review new pull requests by yourself",
        "review the new pull requests yourself",
    ],
)
def test_a_plain_sentence_starts_the_reviews(sentence):
    assert plain_words.pick(sentence) == ("pr_reviews", "")


@pytest.mark.parametrize(
    "sentence", ["review this pull request", "pull request 12 kendin incele deme"]
)
def test_other_sentences_do_not_start_reviews(sentence):
    assert plain_words.pick(sentence) != ("pr_reviews", "")


def test_no_watch_starts_without_a_yes(console_shell, home, monkeypatch):  # noqa: F811
    monkeypatch.setattr(
        pr_review_watch.shutil if False else __import__("shutil"), "which", lambda _n: "/x/gh"
    )

    async def choose(question, options, default=""):
        return ""

    monkeypatch.setattr(console_shell.screen, "choose_async", choose)
    asyncio.run(console_shell._command_when("reviews"))
    assert console_shell._watches == []


def test_a_yes_starts_one_watch_that_can_be_stopped(console_shell, home, monkeypatch):  # noqa: F811
    monkeypatch.setattr(shutil, "which", lambda _n: "/x/gh")
    monkeypatch.setattr(pr_review_watch, "pulls_now", lambda root, run=None: [])

    async def choose(question, options, default=""):
        return "yes"

    monkeypatch.setattr(console_shell.screen, "choose_async", choose)

    async def start_and_stop():
        await console_shell._command_when("reviews")
        assert len(console_shell._watches) == 1
        watch, task = console_shell._watches[0]
        assert watch.spec.label == "reviews"
        task.cancel()

    asyncio.run(start_and_stop())
