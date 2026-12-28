# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Finding a command by what it does, the short list of "/", and the nearest name."""

from prompt_toolkit.completion import CompleteEvent
from prompt_toolkit.document import Document

from anka.cli import language
from anka.cli.commands import COMMAND_LIST, COMMON, find_commands, suggest_command
from anka.cli.ui.composer import AnkaCompleter


def _names(text):
    completer = AnkaCompleter()
    return [
        completion.text
        for completion in completer.get_completions(
            Document(text=text, cursor_position=len(text)),
            CompleteEvent(completion_requested=True),
        )
    ]


def test_a_word_for_what_a_command_does_finds_it():
    names = [command.name for command in find_commands("back")]
    # The command of that name first, then what brings something back.
    assert names[:4] == ["/backup", "/undo", "/redo", "/rewind"]


def test_a_turkish_word_finds_the_command_in_turkish():
    previous = language.current()
    language.use("tr")
    try:
        assert [command.name for command in find_commands("geri")][:3] == [
            "/undo",
            "/redo",
            "/rewind",
        ]
    finally:
        language.use(previous)


def test_a_small_typo_is_forgiven_and_names_are_matched_first():
    assert find_commands("bck")[0].name in {"/undo", "/rewind"}
    assert find_commands("undo")[0].name == "/undo"


def test_the_bare_slash_shows_the_common_commands_only():
    assert _names("/") == list(COMMON)
    assert len(COMMON) < len(COMMAND_LIST)


def test_completion_after_the_slash_uses_the_meaning():
    assert "/undo" in _names("/geri")


def test_a_mistyped_name_suggests_the_nearest_command_or_the_one_it_means():
    assert suggest_command("/undoo") == "/undo"
    assert suggest_command("/zzzq") is None


def test_a_phrase_in_plain_words_finds_the_command_it_names():
    # Every meaningful word of the phrase finds a word of the command; "the" and "my" count for nothing.
    assert [command.name for command in find_commands("undo the last change")][0] == "/undo"
    # Most of the words are enough when one of them is the command's own name.
    assert "/commit" in [command.name for command in find_commands("commit my work")]
    assert "/rewind" in [command.name for command in find_commands("go back to an earlier point")]
