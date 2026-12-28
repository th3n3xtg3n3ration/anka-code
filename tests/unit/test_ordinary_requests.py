# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Ordinary coding requests that sound close to a console command must not start one.

tests/data/ordinary_requests.tsv: one request per line, a tab, and "none" (no action). The plain
sentences are checked here without a model; the model's own picks are measured separately.
"""

from pathlib import Path

from anka.cli import everyday_words, plain_words, route

DATA = Path(__file__).resolve().parents[1] / "data" / "ordinary_requests.tsv"


def requests():
    rows = [line.split("\t") for line in DATA.read_text(encoding="utf-8").splitlines() if line]
    return [(text, expected) for text, expected in rows]


def test_there_are_at_least_sixty_requests_in_both_languages():
    rows = requests()
    assert len(rows) >= 60
    turkish = [text for text, _ in rows if any(ch in text for ch in "ıİğĞşŞöÖüÜçÇ")]
    assert len(turkish) >= 20 and len(rows) - len(turkish) >= 20


def test_no_ordinary_request_starts_a_plain_action():
    for text, expected in requests():
        assert expected == "none"
        assert plain_words.pick(text) is None, text
        assert everyday_words.pick(text) is None, text


def test_a_stop_needs_the_word_for_all():
    assert route.NAMED["stop"].search("stop the mascot's moods") is None
    assert route.NAMED["stop"].search("hepsini durdur")
    assert route.NAMED["stop"].search("stop everything now")


def test_stop_everything_and_a_saved_talk_are_known_in_each_language():
    for text in (
        "arrête tout",
        "stoppe alles",
        "detén todo",
        "ferma tutto",
        "全部停止",
        "모두 중지",
    ):
        assert route.NAMED["stop"].search(text), text
    for text in ("ouvre la discussion d'hier", "открой чат", "son konuşmayı aç", "打开对话"):
        assert route.NAMED["open"].search(text), text
    assert not route.NAMED["open"].search("open an issue")
