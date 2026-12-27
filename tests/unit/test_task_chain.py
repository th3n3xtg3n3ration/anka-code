# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A task "after this one" starts only once that one has succeeded; when the one before it does
not succeed, the chained task is cancelled with the reason, and nothing waits forever."""

import pytest
from typer.testing import CliRunner

from anka.cli import plain_words
from anka.cli.main import app
from anka.kernel.store import CANCELLED, FAILED, SUCCEEDED, TaskStore


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "home"))
    return TaskStore(tmp_path / "tasks.db")


def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    return root


def test_a_chained_task_waits_for_the_one_before_it(store, tmp_path):
    root = project(tmp_path)
    first = store.submit(root, "write the tests")
    second = store.submit(root, "then the docs", after=first.id)
    assert second.after == first.id
    assert store.claim_task(second.id, "worker-1") is None  # The first has not succeeded yet.
    taken = store.claim_next(root, "worker-1")
    assert taken.id == first.id
    store.finish(first.id, "worker-1", SUCCEEDED)
    assert store.claim_task(second.id, "worker-2") is not None


def test_a_chained_task_is_cancelled_when_the_one_before_it_fails(store, tmp_path):
    root = project(tmp_path)
    first = store.submit(root, "write the tests")
    second = store.submit(root, "then the docs", after=first.id)
    store.claim_next(root, "worker-1")
    store.finish(first.id, "worker-1", FAILED, "boom")
    assert store.get(second.id).status == CANCELLED
    assert "did not succeed" in store.get(second.id).error


def test_cancelling_the_one_before_it_cancels_the_chained_one(store, tmp_path):
    root = project(tmp_path)
    first = store.submit(root, "write the tests")
    second = store.submit(root, "then the docs", after=first.id)
    store.cancel(first.id)
    assert store.get(second.id).status == CANCELLED


def test_stopping_a_running_one_does_not_cancel_the_chained_one(store, tmp_path):
    root = project(tmp_path)
    first = store.submit(root, "write the tests")
    second = store.submit(root, "then the docs", after=first.id)
    store.claim_next(root, "worker-1")
    store.cancel(first.id)  # Only asks the worker to stop; the first is still running.
    assert store.get(second.id).status == "queued"


def test_a_task_that_did_not_succeed_cannot_be_waited_for(store, tmp_path):
    root = project(tmp_path)
    first = store.submit(root, "write the tests")
    store.claim_next(root, "worker-1")
    store.finish(first.id, "worker-1", FAILED, "boom")
    with pytest.raises(ValueError):
        store.submit(root, "then the docs", after=first.id)
    with pytest.raises(ValueError):
        store.submit(root, "then the docs", after="task-nothere0")


def test_the_command_line_queues_after_a_task(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "home"))
    root = project(tmp_path)
    first = TaskStore().submit(root, "write the tests")
    cli = CliRunner()
    done = cli.invoke(
        app, ["queue", "add", "then the docs", "--after", first.id, "--root", str(root)]
    )
    assert done.exit_code == 0, done.output
    both = cli.invoke(
        app, ["queue", "add", "x", "--after", first.id, "--every", "1d", "--root", str(root)]
    )
    assert both.exit_code != 0


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("write the docs after task-0123456789", ("queue_after", "task-0123456789 write the docs")),
        ("task-0123456789'den sonra dokümanı yaz", ("queue_after", "task-0123456789 dokümanı yaz")),
    ],
)
def test_a_sentence_about_a_chained_task(text, expected):
    assert plain_words.pick(text) == expected


def test_a_near_miss_is_a_normal_request():
    assert plain_words.pick("write the docs after lunch") is None


def test_a_paused_task_before_it_holds_the_chained_one_back(store, tmp_path):
    root = project(tmp_path)
    first = store.submit(root, "write the tests")
    store.submit(root, "then the docs", after=first.id)
    store.pause(first.id)
    assert store.claim_next(root, "worker-1") is None  # Oldest first, but the chain waits.
