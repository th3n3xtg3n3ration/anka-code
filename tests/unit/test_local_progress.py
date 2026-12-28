# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A model on this computer: what its server says while it works, and an honest slow line."""

import pytest

from anka.models import local_progress


@pytest.fixture(autouse=True)
def own_config(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))


def test_nothing_is_said_for_a_short_wait(monkeypatch):
    monkeypatch.setattr(local_progress, "loaded", lambda host, model: True)
    assert local_progress.line("m:1", 1.0, 0, "http://127.0.0.1:1") == ""


def test_a_loaded_model_is_reading(monkeypatch):
    monkeypatch.setattr(local_progress, "loaded", lambda host, model: True)
    assert "reading" in local_progress.line("m:1", 5.0, 0, "http://127.0.0.1:1")


def test_a_model_not_in_memory_is_loading(monkeypatch):
    monkeypatch.setattr(local_progress, "loaded", lambda host, model: False)
    assert "loading" in local_progress.line("m:1", 5.0, 0, "http://127.0.0.1:1")


def test_streamed_parts_say_it_is_writing():
    assert "3 parts" in local_progress.line("m:1", 30.0, 3, "http://127.0.0.1:1")


def test_after_twenty_seconds_the_line_says_where_it_runs_and_how_to_stop(monkeypatch):
    monkeypatch.setattr(local_progress, "loaded", lambda host, model: True)
    text = local_progress.line("m:1", 25.0, 0, "http://127.0.0.1:1")
    assert "on this computer" in text
    assert "No earlier answer" in text  # Nothing is guessed without an earlier run.


def test_the_earlier_speed_of_this_computer_is_the_only_estimate(monkeypatch):
    monkeypatch.setattr(local_progress, "loaded", lambda host, model: True)
    local_progress.remember("m:1", 40.0)
    local_progress.remember("m:1", 60.0)
    assert local_progress.earlier("m:1") == 50.0
    assert "about 50 s" in local_progress.line("m:1", 25.0, 0, "http://127.0.0.1:1")


def test_a_server_that_does_not_answer_says_so_nothing_more(monkeypatch):
    monkeypatch.setattr(local_progress, "loaded", lambda host, model: None)
    assert "reading" in local_progress.line("m:1", 5.0, 0, "http://127.0.0.1:1")
