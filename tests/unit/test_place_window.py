# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The places and jobs page: read only, every value escaped, opened in one window of its own."""

from __future__ import annotations

import asyncio

from anka.cli import place_console, place_window
from anka.execution import places


def job(task: str = "tidy", status: str = "done", job_id: str = "a1b2c3d4e5f6") -> places.Job:
    return places.Job(job_id, "gpu", "gpu.local", task, status, 3, 0.0)


def test_the_page_has_no_script_and_no_form():
    text = place_window.page({"gpu": places.Place("gpu", "gpu.local")}, [job()])
    assert "<script" not in text.lower()
    assert "<form" not in text.lower()
    assert "<a " not in text.lower()


def test_a_hostile_task_is_shown_as_text_not_markup():
    text = place_window.page({}, [job(task="<img src=x onerror=alert(1)> & 'quote'")])
    assert "<img" not in text
    assert "&lt;img src=x onerror=alert(1)&gt; &amp; &#x27;quote&#x27;" in text


def test_the_page_lists_places_and_recent_jobs_and_says_it_is_read_only():
    text = place_window.page({"gpu": places.Place("gpu", "gpu.local")}, [job(status="failed")])
    assert "gpu.local" in text and "failed" in text and "a1b2c3d4e5f6" in text
    assert "Read only" in text or "Yalnızca okunur" in text


def test_the_page_says_so_when_there_is_nothing():
    text = place_window.page({}, [])
    assert "No places yet." in text or "Henüz yer yok." in text


def test_show_opens_the_page_once_with_its_title():
    opened = []
    message = place_window.show(
        {}, [job()], opener=lambda html, title: opened.append((html, title))
    )
    assert len(opened) == 1 and opened[0][0].startswith("<!doctype html>")
    assert message


def test_without_pywebview_the_console_says_so():
    def no_window(html, title):
        raise ImportError("No module named 'webview'")

    message = place_window.show({}, [], opener=no_window)
    assert "pywebview" in message


class FakeConsole:
    def __init__(self) -> None:
        self.lines = []

    def print(self, text, **kwargs) -> None:
        self.lines.append(str(text))


class FakeShell:
    def __init__(self) -> None:
        self.console = FakeConsole()


def test_place_window_in_the_console_opens_the_page(monkeypatch):
    seen = []
    monkeypatch.setattr(
        place_window, "show", lambda found, jobs: seen.append(sorted(found)) or "opened"
    )
    monkeypatch.setattr(places, "load_places", lambda: {"gpu": places.Place("gpu", "gpu.local")})
    monkeypatch.setattr(places, "list_jobs", lambda: [])
    shell = FakeShell()
    asyncio.run(place_console.command(shell, "window"))
    assert seen == [["gpu"]]
    assert shell.console.lines == ["opened"]
