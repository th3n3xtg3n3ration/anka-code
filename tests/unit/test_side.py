# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/side: a question on the side with everything known; back or drop, and the box says so."""

import asyncio

import pytest

from anka.cli.commands import COMMAND_LIST
from anka.conversation.session import ConversationTurn
from anka.execution.checkpoint import CheckpointStore
from tests.unit.test_say_it import shell  # noqa: F401  (the console fixture)

# ruff: noqa: F811


def start_with_a_request(shell):
    session = shell.agent.sessions.get_or_create_session()
    session.add_turn(ConversationTurn("turn-1", "fix the parser", "Fixed the lexer."))
    shell.agent.sessions.save_session(session)
    return session.session_id


def test_side_starts_a_copy_that_knows_the_conversation_and_the_main_one_stays(shell):
    main = start_with_a_request(shell)
    asyncio.run(shell._command_side(""))
    side_id = shell.agent.sessions.get_or_create_session().session_id
    assert side_id != main and shell._side[:2] == (main, side_id)
    assert shell.screen.in_side is True
    assert [turn.user_prompt for turn in shell.agent.sessions.get_or_create_session().turns] == [
        "fix the parser"
    ]
    assert len(shell.agent.sessions.resume(main).turns) == 1


def test_back_returns_with_a_short_summary_and_the_side_is_kept_apart(shell):
    main = start_with_a_request(shell)
    asyncio.run(shell._command_side(""))
    side = shell.agent.sessions.get_or_create_session()
    side.add_turn(ConversationTurn("turn-2", "what about the lexer?", "It reads tokens twice."))
    shell.agent.sessions.save_session(side)
    shell.view.last_answer = "It reads tokens twice."
    asyncio.run(shell._command_side("back"))
    assert shell.agent.sessions.get_or_create_session().session_id == main
    assert shell._side is None and shell.screen.in_side is False
    assert len(shell.agent.sessions.resume(main).turns) == 1
    assert shell.agent.sessions.resume(side.session_id).turns[-1].assistant_response
    assert any("It reads tokens twice." in m.content for m in shell.agent.messages)


def test_drop_leaves_nothing_of_the_side_conversation(shell):
    main = start_with_a_request(shell)
    asyncio.run(shell._command_side(""))
    side_id = shell.agent.sessions.get_or_create_session().session_id
    asyncio.run(shell._command_side("drop"))
    assert shell.agent.sessions.get_or_create_session().session_id == main
    assert not (shell.agent.sessions.storage_dir / f"{side_id}.json").exists()


def test_a_side_inside_a_side_and_back_without_one_are_refused(shell):
    start_with_a_request(shell)
    with pytest.raises(RuntimeError, match="not in a side conversation"):
        asyncio.run(shell._command_side("back"))
    asyncio.run(shell._command_side(""))
    with pytest.raises(RuntimeError, match="already"):
        asyncio.run(shell._command_side(""))


def test_a_side_needs_a_conversation_to_start_from(shell):
    with pytest.raises(RuntimeError, match="nothing to start"):
        asyncio.run(shell._command_side(""))


def test_files_changed_on_the_side_stay_changed_and_are_said_so(shell):
    start_with_a_request(shell)
    asyncio.run(shell._command_side(""))
    checkpoint = CheckpointStore(shell.root_path).begin("on the side")
    checkpoint.write("made_on_side.txt", b"x\n")
    checkpoint.finish()
    asyncio.run(shell._command_side("back"))
    assert (shell.root_path / "made_on_side.txt").read_bytes() == b"x\n"
    assert "stay changed" in shell.console.file.getvalue()


def test_the_box_title_says_side_while_it_is_open(shell):
    start_with_a_request(shell)
    asyncio.run(shell._command_side(""))
    assert shell.screen.status().title == "Side conversation"
    asyncio.run(shell._command_side("drop"))
    assert shell.screen.status().title != "Side conversation"


def test_side_is_a_command_and_btw_stays():
    names = {command.name for command in COMMAND_LIST}
    assert "/side" in names and "/btw" in names


def test_back_without_a_word_on_the_side_brings_no_answer_of_the_main_one(shell):
    start_with_a_request(shell)
    asyncio.run(shell._command_side(""))
    asyncio.run(shell._command_side("back"))
    assert "Fixed the lexer." not in shell.console.file.getvalue()
    assert not any("side conversation ended" in str(m.content) for m in shell.agent.messages)


def test_a_new_conversation_leaves_the_side_one(shell):
    start_with_a_request(shell)
    asyncio.run(shell._command_side(""))
    asyncio.run(shell._command_new(""))
    assert shell._side is None and shell.screen.in_side is False
