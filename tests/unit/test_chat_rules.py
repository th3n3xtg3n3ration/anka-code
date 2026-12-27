# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tests for the rules every chat app shares: who gets what, held proposals, words and limits."""

from __future__ import annotations

import os
import stat

import pytest

from anka.cli import chat_rules, language
from anka.cli.chat_rules import (
    GROUP,
    HELD_MAX,
    HELD_SECONDS,
    PRIVATE,
    Held,
    approval_of,
    clean,
    command_of,
    right_of,
)


@pytest.fixture(autouse=True)
def english():
    language.use("en")
    yield
    language.use("en")


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.mark.parametrize(
    "text, word",
    [
        ("status", "status"),
        ("  DURUM ", "status"),
        ("/status@anka_bot", "status"),
        ("evet", "yes"),
        ("dur", "stop"),
        ("status please", ""),
        ("", ""),
    ],
)
def test_only_the_few_words_are_commands(text, word):
    assert command_of(text) == word


@pytest.mark.parametrize(
    "text, found",
    [
        ("approve 3", ("approve", 3)),
        ("onayla #12", ("approve", 12)),
        ("refuse 4", ("refuse", 4)),
        ("reddet 5", ("refuse", 5)),
        ("approve x", None),
        ("approve 9999999", None),
        ("please approve 3", None),
    ],
)
def test_an_owner_word_with_a_number_approves_or_refuses(text, found):
    assert approval_of(text) == found


def test_who_gets_what_in_each_place():
    owner_private = right_of(PRIVATE, owner=True, member=False)
    assert owner_private.reply and owner_private.work
    assert "stop" in owner_private.words
    assert right_of(PRIVATE, owner=False, member=False).reply is False
    group_member = right_of(GROUP, owner=False, member=True)
    assert group_member.reply and not group_member.work
    assert group_member.words == ("status", "help")  # No stop, no yes, no away in a group.
    assert right_of(GROUP, owner=False, member=False).reply is False
    assert right_of(GROUP, owner=True, member=False).work is False  # The owner's words wait too.


def test_clean_keeps_one_printable_line():
    assert clean("Ali\x00\n  Veli\t", 40) == "Ali Veli"
    assert clean("x" * 500, 10) == "x" * 10
    assert clean(None, 10) == ""


def test_a_proposal_is_kept_and_taken_once(tmp_path):
    held = Held(tmp_path / "held.json", clock=Clock())
    number = held.add("slack", str(tmp_path), "Ali U9", "fix the typo")
    assert number == 1
    assert held.items()[0]["text"] == "fix the typo"
    found = held.find(1)
    assert found["workspace"] == str(tmp_path)
    held.drop(1)
    assert held.find(1) is None
    assert held.add("slack", str(tmp_path), "Ali U9", "next") == 2


def test_no_more_than_the_limit_waits(tmp_path):
    held = Held(tmp_path / "held.json", clock=Clock())
    for index in range(HELD_MAX):
        assert held.add("slack", str(tmp_path), "x", f"task {index}") is not None
    assert held.add("slack", str(tmp_path), "x", "one too many") is None


def test_a_proposal_older_than_a_day_is_dropped(tmp_path):
    clock = Clock()
    held = Held(tmp_path / "held.json", clock=clock)
    held.add("slack", str(tmp_path), "x", "old")
    clock.now += HELD_SECONDS + 1
    assert held.items() == []
    assert held.find(1) is None


def test_a_damaged_file_is_not_taken_as_empty(tmp_path):
    path = tmp_path / "held.json"
    path.write_text("{not json", encoding="utf-8")
    held = Held(path, clock=Clock())
    assert held.items() == []
    assert held.add("discord", str(tmp_path), "x", "fine") is None  # Kept for the owner to look at.


def test_a_failed_write_keeps_the_old_proposals(tmp_path, monkeypatch):
    held = Held(tmp_path / "held.json", clock=Clock())
    held.add("slack", str(tmp_path), "x", "first")

    def broken(path, data):
        raise OSError("disk full")

    monkeypatch.setattr(chat_rules, "atomic_write", broken)
    with pytest.raises(OSError):
        held.add("slack", str(tmp_path), "x", "second")
    monkeypatch.undo()
    assert [item["text"] for item in held.items()] == ["first"]


@pytest.mark.skipif(os.name == "nt", reason="Windows keeps no unix mode")
def test_the_file_of_proposals_is_private(tmp_path):
    held = Held(tmp_path / "chat" / "held.json", clock=Clock())
    held.add("slack", str(tmp_path), "x", "a")
    assert stat.S_IMODE(os.stat(tmp_path / "chat" / "held.json").st_mode) == 0o600


def test_a_number_is_never_used_again_after_it_is_decided_or_expired(tmp_path):
    clock = Clock()
    held = Held(tmp_path / "held.json", clock=clock)
    assert held.add("slack", str(tmp_path), "x", "first") == 1
    held.drop(1)
    assert held.add("slack", str(tmp_path), "x", "second") == 2
    clock.now += HELD_SECONDS + 5  # Expired: gone from the list, but its number is not reissued.
    assert held.add("slack", str(tmp_path), "x", "third") == 3
    assert held.find(1) is None


def test_a_damaged_file_stops_new_proposals_instead_of_restarting_the_numbers(tmp_path):
    path = tmp_path / "held.json"
    held = Held(path, clock=Clock())
    held.add("slack", str(tmp_path), "x", "first")
    path.write_text("{damaged", encoding="utf-8")
    assert held.add("slack", str(tmp_path), "x", "second") is None  # Not number 1 again.
    assert held.find(1) is None
