# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""News of finished work in Slack, Discord and Teams: the shared News, its quiet hours, where it goes."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict, List

import pytest

from anka.cli import chat_news, chat_team, language
from anka.cli.chat_news import News
from anka.cli.chat_outbox import Outbox


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch) -> Path:
    folder = tmp_path / "config"
    folder.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(folder))
    yield folder
    language.use("en")


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _payload(*finished: tuple) -> Dict[str, Any]:
    done = [
        {"id": f"t{i}", "status": status, "description": name, "test": tests}
        for i, (status, name, tests) in enumerate(finished)
    ]
    return {"queue": {"columns": {"done": done, "failed": []}}, "runs": []}


def test_a_finished_task_is_news_once_and_quiet_hours_hold_it(tmp_path, monkeypatch):
    looks: List[Dict[str, Any]] = [_payload(), _payload(("succeeded", "fix the parser", "passed"))]
    monkeypatch.setattr(
        chat_news, "look_payload", lambda *args: looks.pop(0) if len(looks) > 1 else looks[0]
    )
    quiet = {"on": True}
    clock = Clock()
    news = News(tmp_path, clock, quiet=lambda: quiet["on"])
    assert news.tick() is None  # The first look takes the start.
    assert news.tick() is None  # Quiet hours: the line waits.
    quiet["on"] = False
    clock.now += 10
    assert news.tick() == "Finished: fix the parser. tests passed."


def test_quiet_hours_are_read_from_the_settings(tmp_path, monkeypatch):
    from anka.cli.config import manager

    class Settings:
        quiet_hours = "00:00-23:59"

    class Manager:
        def __init__(self, workspace):
            pass

        def load_config(self):
            return Settings()

    monkeypatch.setattr(manager, "ConfigManager", Manager)
    clock = Clock()
    now_quiet = chat_news.quiet_check(tmp_path, clock)
    assert now_quiet() is True
    Settings.quiet_hours = ""
    clock.now += 120  # Read again once a minute.
    assert now_quiet() is False


class FakeLink:
    def __init__(self) -> None:
        self.sent: List[tuple] = []

    def send(self, conversation: str, text: str, thread: str = "") -> None:
        self.sent.append((conversation, text))


def _run_loop(app: str, workspace: Path, link: FakeLink, monkeypatch, rounds: int) -> None:
    from anka.cli import chat_team as module

    monkeypatch.setattr(module.time, "sleep", lambda seconds: None)
    outbox = Outbox()
    calls = {"n": 0}

    def should_stop() -> bool:
        calls["n"] += 1
        return calls["n"] > rounds

    chat_team.news_loop(app, workspace, link, outbox, should_stop)


def test_slack_news_goes_to_the_owners_private_chat(tmp_path, monkeypatch, home):
    looks = [_payload(), _payload(("failed", "fix the build", ""))]
    monkeypatch.setattr(
        chat_news, "look_payload", lambda *args: looks.pop(0) if len(looks) > 1 else looks[0]
    )
    chat_team.save_state("slack", {"owner": "U1", "members": [], "dm": "D1", "approvals": False})
    link = FakeLink()
    _run_loop("slack", tmp_path, link, monkeypatch, rounds=3)
    assert link.sent == [("D1", "Failed: fix the build.")]


def test_discord_news_goes_to_the_channel_the_owner_named(tmp_path, monkeypatch, home):
    looks = [_payload(), _payload(("succeeded", "add the form", "failed"))]
    monkeypatch.setattr(
        chat_news, "look_payload", lambda *args: looks.pop(0) if len(looks) > 1 else looks[0]
    )
    chat_team.save_state(
        "discord", {"owner": "1", "members": [], "dm": "9", "approvals": False, "news": "555"}
    )
    link = FakeLink()
    _run_loop("discord", tmp_path, link, monkeypatch, rounds=3)
    assert link.sent == [("555", "Finished: add the form. tests failed.")]


def test_news_command_names_a_channel_only_after_a_yes(home, tmp_path):
    from anka.cli import chat_cmd

    chat_team.save_state("slack", {"owner": "U1", "members": [], "dm": "D1", "approvals": False})
    echoed: List[str] = []
    asked: List[str] = []

    def no(question: str) -> bool:
        asked.append(question)
        return False

    assert chat_cmd.news("slack", "C0123ABC", echoed.append, no) == 1
    assert chat_team.load_state("slack")["news"] == ""  # No yes, no channel.
    assert asked and "C0123ABC" in asked[0]
    assert chat_cmd.news("slack", "C0123ABC", echoed.append, lambda q: True) == 0
    assert chat_team.load_state("slack")["news"] == "C0123ABC"
    assert chat_cmd.news("slack", "me", echoed.append, no) == 0
    assert chat_team.load_state("slack")["news"] == ""


def test_news_for_an_app_without_an_owner_is_refused(home, tmp_path):
    from anka.cli import chat_cmd

    echoed: List[str] = []
    assert chat_cmd.news("discord", "me", echoed.append, lambda q: True) == 1


def test_the_news_command_reads_channel_and_me_from_the_terminal_words(home, tmp_path):
    from anka.cli import chat_cmd

    chat_team.save_state("slack", {"owner": "U1", "members": [], "dm": "D1", "approvals": False})
    echoed: List[str] = []
    assert (
        chat_cmd.main(
            ["news", "slack", "channel", "C0123ABC"],
            tmp_path,
            echoed.append,
            lambda q: "",
            lambda q: True,
        )
        == 0
    )
    assert chat_team.load_state("slack")["news"] == "C0123ABC"
    assert (
        chat_cmd.main(
            ["news", "slack", "me"], tmp_path, echoed.append, lambda q: "", lambda q: True
        )
        == 0
    )
    assert chat_team.load_state("slack")["news"] == ""
    assert (
        chat_cmd.main(
            ["news", "slack", "channel"], tmp_path, echoed.append, lambda q: "", lambda q: True
        )
        == 1
    )


def test_a_paused_repeated_task_is_news_once(tmp_path, monkeypatch):
    from anka.kernel.store import PAUSE_AFTER, PAUSED_LINE, TaskStore

    monkeypatch.setattr(chat_news, "look_payload", lambda *args: _payload())
    store = TaskStore(chat_news._tasks_path())
    root = tmp_path / "project"
    root.mkdir()
    plan = store.repeat(root, "check the build", "1d")
    clock = Clock()
    news = News(root, clock)
    assert news.tick() is None  # The first look takes the start.
    with sqlite3.connect(chat_news._tasks_path()) as db:  # What three failures in a row do.
        db.execute("UPDATE schedules SET paused = 1 WHERE id = ?", (plan.id,))
    clock.now += 10
    told = PAUSED_LINE.format(id=plan.id, count=PAUSE_AFTER)
    assert news.tick() == told
    clock.now += 10
    assert news.tick() is None  # Once: the next look does not say it again.
    assert store.paused_schedules(root) == [plan.id]  # Read, not taken: the console still gets it.
