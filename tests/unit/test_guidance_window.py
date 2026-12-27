# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Accepted guidance is fitted to the model's window; a same page is no new proposal."""

import pytest

from anka.agent.guidance import (
    CUT,
    DEFAULT_WINDOW,
    MAX_GUIDANCE,
    MAX_GUIDANCE_CHARS,
    Guidance,
    GuidanceStore,
    fitted,
    room_chars,
)
from anka.agent.sources import MAX_PAGE_CHARS
from tests.scripted import MODEL
from tests.unit.test_agent import make, project  # noqa: F401
from tests.unit.test_console import choosing, console_shell  # noqa: F401
from tests.unit.test_guidance import URL, Page, world  # noqa: F401

PAGE = "Use tabs for indents.\n"


def item(url, accepted):
    return Guidance(url, accepted, None, 0.0)


def test_the_room_is_a_share_of_the_window_and_never_above_five_pages():
    assert room_chars(32_000) == 32_000  # a quarter of 32,000 tokens of four characters each
    assert room_chars(0) == DEFAULT_WINDOW  # the window is not known yet
    assert room_chars(10**9) == MAX_GUIDANCE_CHARS == MAX_GUIDANCE * MAX_PAGE_CHARS


def test_texts_that_fit_are_all_given_and_none_is_cut():
    given, cut = fitted([item("https://a", "x" * 10), item("https://b", "y" * 10)], 32_000)
    assert [url for url, _text in given] == ["https://a", "https://b"] and cut == []


def test_a_text_over_the_room_is_cut_and_says_so_and_later_ones_are_left_out():
    items = [item("https://a", "x" * 40_000), item("https://b", "y" * 9_000)]
    given, cut = fitted(items, 32_000)
    total = sum(len(text) for _url, text in given)
    assert total <= 32_000 and given[0][1].endswith(CUT)
    assert cut == ["https://a", "https://b"] and len(given) == 1


def test_five_full_pages_never_fill_more_than_the_window_allows():
    items = [item(f"https://p{n}", "z" * MAX_PAGE_CHARS) for n in range(MAX_GUIDANCE)]
    given, cut = fitted(items, 128_000)
    assert sum(len(text) for _url, text in given) <= 128_000
    assert len(cut) >= MAX_GUIDANCE - 1


def test_a_fetched_page_equal_to_the_accepted_one_is_no_new_proposal(world):  # noqa: F811
    store = GuidanceStore(world)
    store.add(URL, fetch=Page(PAGE))
    store.accept(URL)
    store.refresh(URL, fetch=Page(PAGE))
    assert store.all()[0].proposed is None
    with pytest.raises(Exception, match="Nothing new"):
        store.accept(URL)


def test_a_changed_page_is_a_proposal_again(world):  # noqa: F811
    store = GuidanceStore(world)
    store.add(URL, fetch=Page(PAGE))
    store.accept(URL)
    store.refresh(URL, fetch=Page("Use spaces.\n"))
    assert store.all()[0].proposed == "Use spaces.\n"


async def test_the_model_gets_the_cut_text_marked_in_its_system_prompt(project):  # noqa: F811
    store = GuidanceStore(project)
    store.add(URL, fetch=Page("g" * 60_000))
    store.accept(URL)
    agent, gateway, _events = make(project, "Done.", window=8_000)
    await agent.run("hello", model=MODEL)
    prompt = gateway.requests[0].system_prompt
    assert CUT in prompt and "g" * 60_000 not in prompt
    # The window of 8,000 tokens leaves a quarter of it for guidance: 8,000 characters at most.
    assert prompt.count("g") <= 8_000


def test_the_accept_question_shows_the_size_before_the_yes(console_shell, monkeypatch):  # noqa: F811
    GuidanceStore(console_shell.root_path).add(URL, fetch=Page("Use tabs.\n" * 300))
    seen = []

    async def choose(title, options, *_rest, **_named):
        seen.append((title, [option.hint for option in options]))
        return ""

    monkeypatch.setattr(console_shell.screen, "choose_async", choose)
    console_shell.run("/guidance accept 1")
    title, hints = seen[0]
    assert URL in title and "characters, about" in hints[0]


def test_init_offers_the_overview_in_one_line_at_its_end(console_shell, monkeypatch):  # noqa: F811
    async def no_agent(*_args, **_kwargs):
        return None

    monkeypatch.setattr(console_shell, "_run_agent", no_agent)
    shown = console_shell.run("/init")
    assert shown.count("/overview") == 1 and "standing overview" in shown
