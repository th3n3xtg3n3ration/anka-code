# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/resume with words: the conversations of this project that have them, all projects with all."""

import asyncio
import time

import pytest

from anka.conversation.session import ConversationTurn, SessionManager
from tests.unit.test_say_it import shell  # noqa: F401  (the console fixture)

# The fixture's choice list is recorded by the console; these tests read it, so no prompt shows.
# ruff: noqa: F811


def stored(manager, workspace, request, answer="Done.", title=""):
    manager.start_new()
    session = manager.get_or_create_session()
    session.workspace, session.title = str(workspace), title
    session.add_turn(ConversationTurn("turn-1", request, answer))
    manager.save_session(session)
    return session.session_id


def test_words_list_only_this_projects_conversations_with_those_words(shell):
    root = str(shell.root_path)
    manager = shell.agent.sessions
    mine = stored(manager, root, "fix the parser", answer="The lexer was wrong.")
    stored(manager, root, "rename a variable")
    stored(manager, "/elsewhere", "parser in another project")
    shell.answer = ""
    asyncio.run(shell._command_resume("lexer"))
    title, options = shell.questions[0]
    assert title == "Which conversation?" and options == [mine]
    assert shell.ran == []  # Nothing is opened unless it is chosen.


def test_the_row_shows_the_words_as_they_were_found(shell):
    manager = shell.agent.sessions
    stored(manager, str(shell.root_path), "a request", answer="The LEXER was wrong here.")
    captured = []

    async def choose(title, options, selected=None, **_named):
        captured.extend(options)
        return ""

    shell.screen.choose_async = choose
    asyncio.run(shell._command_resume("lexer"))
    assert "LEXER was wrong" in captured[0].hint


def test_the_words_match_titles_and_requests_too(shell):
    manager = shell.agent.sessions
    titled = stored(manager, str(shell.root_path), "x", title="Billing rewrite")
    shell.answer = titled
    asyncio.run(shell._command_resume("billing"))
    assert shell.questions[0][1] == [titled]


def test_no_match_says_so_and_nothing_is_opened(shell):
    with pytest.raises(RuntimeError, match="No conversation has these words"):
        asyncio.run(shell._command_resume("zebra"))
    assert shell.questions == []


def test_all_lists_other_projects_but_never_opens_them_here(shell):
    manager = shell.agent.sessions
    other = stored(manager, "/elsewhere/app", "parser in another project")
    shell.answer = other
    asyncio.run(shell._command_resume("all parser"))
    assert shell.questions[0][1] == [other]
    assert shell.ran == []
    text = shell.console.file.getvalue()
    assert "Start Anka there" in text


def test_a_name_that_exists_resumes_directly(shell):
    manager = shell.agent.sessions
    name = stored(manager, str(shell.root_path), "anything")
    asyncio.run(shell._command_resume(name))
    assert shell.questions == []


def test_five_hundred_conversations_are_searched_with_a_small_list(tmp_path):
    manager = SessionManager(tmp_path / "sessions")
    root = "/project"
    for number in range(500):
        stored(manager, root, f"request {number}", answer=f"answer {number}")
    stored(manager, root, "the needle request", answer="needle")
    started = time.perf_counter()
    found, unreadable = manager.summaries(root, "needle", 50)
    took = time.perf_counter() - started
    assert [item.first_request for item in found] == ["the needle request"] and unreadable == 0
    assert took < 2.0  # Generous: the real goal is 200 ms; the number is reported, not asserted.
