# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/find WORDS: the places of this conversation with the words, newest first, and Enter shows one."""

import asyncio

import pytest

from anka.agent.engine import Compaction
from anka.cli.find import MAX_HITS, search
from anka.protocols.messages import AnkaMessage, MessageRole
from tests.unit.test_say_it import shell  # noqa: F401  (the console fixture)

# ruff: noqa: F811


def request(text):
    return AnkaMessage(MessageRole.USER, text, {"typed": text})


def answer(text):
    return AnkaMessage(MessageRole.ASSISTANT, text, {})


def result(name, text):
    return AnkaMessage(MessageRole.TOOL, text, {"name": name, "tool_call_id": "c1"})


def test_the_newest_places_come_first_with_their_request(shell):
    shell.agent.messages = [
        request("fix the parser"),
        result("run_command", "pytest: the lexer test failed"),
        answer("The lexer was wrong."),
        request("rename the lexer"),
        answer("Renamed it."),
    ]
    hits = search(shell.agent, "lexer")
    kinds = [(hit.place.request, hit.place.kind) for hit in hits]
    assert kinds == [(2, "request"), (1, "answer"), (1, "run_command")]
    assert "lexer" in hits[2].snippet


def test_at_most_eight_hits(shell):
    shell.agent.messages = [answer(f"note {number} about the cache") for number in range(20)]
    hits = search(shell.agent, "cache")
    assert len(hits) == MAX_HITS
    assert hits[0].place.text == "note 19 about the cache"


def test_the_part_before_a_summary_is_searched_too(shell):
    shell.agent.compactions = [Compaction(messages=[request("the old migration plan")], points=[])]
    shell.agent.messages = [answer("Going on.")]
    hits = search(shell.agent, "migration")
    assert len(hits) == 1 and hits[0].place.request == 1


def test_case_and_turkish_letters_are_folded(shell):
    shell.agent.messages = [answer("Istanbul ofisi kapandı")]
    assert search(shell.agent, "ISTANBUL")
    assert search(shell.agent, "KAPANDI") and search(shell.agent, "kapandı")
    assert search(shell.agent, "kapanma") == []


def test_a_kept_result_is_found_in_full(shell):
    whole = "start\n" + "filler " * 500 + "the secret marker is here\n"
    kept = shell.agent.sessions.keep_result(whole)
    shell.agent.messages = [
        result("run_command", f"start\n[... cut ...] saved:{kept} gives all of it"),
    ]
    hits = search(shell.agent, "secret marker")
    assert len(hits) == 1 and hits[0].place.kept
    assert "secret marker" in hits[0].place.text


def test_nothing_found_says_so(shell):
    shell.agent.messages = [answer("Done.")]
    with pytest.raises(RuntimeError, match="No place"):
        asyncio.run(shell._command_find("unicorn"))
    assert shell.questions == []


def test_find_without_words_shows_the_usage(shell):
    with pytest.raises(RuntimeError, match="/find <words>"):
        asyncio.run(shell._command_find(""))


def test_enter_shows_the_whole_place(shell):
    long_answer = "first line\n" + "x" * 300 + " the needle\nlast line"
    shell.agent.messages = [request("look"), answer(long_answer)]
    shell.answer = "0"
    asyncio.run(shell._command_find("needle"))
    title, options = shell.questions[0]
    assert title == "Which place?" and len(options) == 1
    shown = shell.console.file.getvalue()
    assert "last line" in shown and "first line" in shown


def test_a_long_place_shows_about_four_thousand_characters_around_the_hit():
    from anka.cli.find import SHOWN_PLACE_CHARS, excerpt

    text = "a" * 20_000 + " the needle sits here " + "b" * 20_000
    shown = excerpt(text, "needle")
    assert len(shown.text) <= SHOWN_PLACE_CHARS
    assert "needle" in shown.text
    assert shown.before + len(shown.text) + shown.after == len(text)
    first, last = shown.marks[0]
    assert shown.text[first:last] == "needle"


def test_every_match_in_the_shown_part_is_marked_with_turkish_letters_folded():
    from anka.cli.find import excerpt

    shown = excerpt("İstanbul ve istanbul, ISTANBUL.", "istanbul")
    assert shown.text == "İstanbul ve istanbul, ISTANBUL."
    assert [shown.text[first:last] for first, last in shown.marks] == [
        "İstanbul",
        "istanbul",
        "ISTANBUL",
    ]


def test_a_short_place_is_shown_whole_without_a_note(shell):
    from anka.cli.find import excerpt

    shown = excerpt("short text", "short")
    assert shown.text == "short text" and shown.before == shown.after == 0


def test_the_shell_says_what_is_left_out_of_a_long_place(shell):
    shell.agent.messages = [answer("x" * 9_000 + " findme " + "y" * 9_000)]
    shell.answer = "0"
    asyncio.run(shell._command_find("findme"))
    shown = shell.console.file.getvalue()
    assert "characters before are left out" in shown
    assert "characters after are left out" in shown
    assert shown.count("x") + shown.count("y") < 4_100
