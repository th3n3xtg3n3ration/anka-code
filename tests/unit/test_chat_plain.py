# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Chat sentences in plain words, and the /chat console command's functions in chat_cmd."""

from __future__ import annotations

from pathlib import Path

import pytest

from anka.cli import chat_cmd, chat_team
from anka.cli.actions import ACTIONS
from anka.cli.plain_words import pick


@pytest.mark.parametrize(
    "sentence, expected",
    [
        ("send report.pdf to me on Slack", ("chat_send", "report.pdf Slack")),
        ("report.pdf'i Slack'ten bana gönder", ("chat_send", "report.pdf Slack")),
        ("set up Slack", ("chat_setup", "Slack")),
        ("Slack'i bağla", ("chat_setup", "Slack")),
        ("connect teams", ("chat_setup", "teams")),
        ("set up teams", ("chat_setup", "teams")),
        ("Teams'i bağla", ("chat_setup", "teams")),
        ("show what waits from chats", ("chat_pending", "")),
        ("sohbetten bekleyenleri göster", ("chat_pending", "")),
    ],
)
def test_chat_sentences_start_the_console_command(sentence, expected):
    name, argument = pick(sentence)
    assert name == expected[0]
    assert argument.lower() == expected[1].lower()
    assert name in ACTIONS and ACTIONS[name].command == "/chat"


@pytest.mark.parametrize(
    "sentence",
    ["send the sales plan to my friend", "gönder bu dosyayı arkadaşıma", "what is slack"],
)
def test_other_sentences_stay_normal_requests(sentence):
    found = pick(sentence)
    assert found is None or not found[0].startswith("chat_")


def test_send_to_the_owner_uses_the_saved_owner(tmp_path: Path, monkeypatch):
    seen = {}
    monkeypatch.setattr(
        chat_team, "load_state", lambda app: {"owner": "U_OWNER", "members": [], "dm": "D1"}
    )
    monkeypatch.setattr(
        chat_cmd,
        "send",
        lambda app, who, file, root, echo, confirm: seen.update(app=app, who=who, file=file) or 0,
    )
    assert (
        chat_cmd.main(["send", "Slack", "report.pdf"], tmp_path, lambda line: None, None, None) == 0
    )
    assert seen == {"app": "slack", "who": "U_OWNER", "file": "report.pdf"}


def test_pending_lists_the_held_proposals(tmp_path: Path, monkeypatch):
    lines = []
    monkeypatch.setattr(chat_cmd, "pending", lambda echo: echo("none") or 0)
    assert chat_cmd.main(["pending"], tmp_path, lines.append, None, None) == 0
    assert lines == ["none"]


def test_send_reads_both_orders_of_app_and_file(tmp_path: Path, monkeypatch):
    seen = []
    monkeypatch.setattr(
        chat_team, "load_state", lambda app: {"owner": "U_OWNER", "members": [], "dm": "D1"}
    )
    monkeypatch.setattr(
        chat_cmd, "send", lambda app, who, file, root, echo, confirm: seen.append((app, file)) or 0
    )
    chat_cmd.main(["send", "notes.txt", "Slack"], tmp_path, lambda line: None, None, None)
    chat_cmd.main(["send", "slack", "notes.txt"], tmp_path, lambda line: None, None, None)
    assert seen == [("slack", "notes.txt"), ("slack", "notes.txt")]


@pytest.mark.parametrize(
    "sentence, expected",
    [
        ("connect telegram", ("chat_setup", "telegram")),
        ("slack bağla", ("chat_setup", "slack")),
        ("telegram'ı bağla", ("chat_setup", "telegram")),
        ("connect discord", ("chat_setup", "discord")),
        ("send the news to the slack channel C123", ("chat_news", "slack C123")),
        ("haberleri slack'te C123 kanalına gönder", ("chat_news", "slack C123")),
        ("send the news to me", ("chat_news_me", "")),
        ("haberleri bana gönder", ("chat_news_me", "")),
        ("no messages between 23 and 7", ("chat_quiet", "23 7")),
        ("23 ile 7 arası mesaj atma", ("chat_quiet", "23 7")),
        ("which messages are waiting?", ("chat_waiting", "")),
        ("bekleyen mesajlar var mı?", ("chat_waiting", "")),
        ("throw away the waiting messages", ("chat_drop", "")),
        ("bekleyen mesajları at", ("chat_drop", "")),
        ("keep listening", ("chat_listen", "")),
        ("stop listening to the chats", ("chat_stop", "")),
        ("sohbetleri dinlemeyi durdur", ("chat_stop", "")),
    ],
)
def test_the_console_sentences_for_connect_news_quiet_and_waiting(sentence, expected):
    name, argument = pick(sentence)
    assert name == expected[0]
    assert argument.lower() == expected[1].lower()
    assert ACTIONS[name].command == "/chat"


def test_the_chat_sentences_are_only_for_chat(tmp_path):
    assert pick("what is the weather in Ankara") is None or not pick(
        "what is the weather in Ankara"
    )[0].startswith("chat_")
