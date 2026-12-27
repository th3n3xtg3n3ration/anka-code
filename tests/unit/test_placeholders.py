# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Placeholders in the user's own commands: $ARGUMENTS, $1..$9, ${2:default} (anka.cli.commands)."""

import pytest

from anka.cli.commands import MissingWord, OwnCommand, own_commands, split_words


def make(template: str) -> OwnCommand:
    return OwnCommand("/x", "test", template)


def test_a_file_without_placeholders_gets_the_argument_after_it():
    assert make("Say hello.").request("to Ada") == "Say hello.\n\nto Ada"
    assert make("Say hello.").request("") == "Say hello."


def test_dollar_arguments_takes_the_whole_argument_as_before():
    assert make("Review $ARGUMENTS now").request("the login code") == "Review the login code now"


def test_numbered_words_come_from_the_argument_and_quotes_count_as_one():
    command = make("Rename ${1} to ${2} in $3")
    assert command.request('old.py "new name.py" src') == "Rename old.py to new name.py in src"


def test_a_default_is_used_when_the_word_is_missing():
    assert make("Check ${1:main}").request("") == "Check main"
    assert make("Check ${1:main}").request("dev") == "Check dev"


def test_a_missing_word_without_default_is_told_and_nothing_is_built():
    with pytest.raises(MissingWord) as caught:
        make("Compare ${1} and ${2}").request("only-one")
    assert "2" in str(caught.value) and isinstance(caught.value, RuntimeError)


def test_bare_numbers_are_placeholders_only_in_a_file_that_uses_another_one():
    # An old file with a price and no placeholder keeps the price as text.
    assert make("The fee is $5 a month").request("x") == "The fee is $5 a month\n\nx"
    assert make("Compare $1 and $2").request("a b") == "Compare $1 and $2\n\na b"
    assert make("Fee ${1:none} and $2").request("9 3") == "Fee 9 and 3"


def test_a_typed_dollar_sign_is_never_read_as_a_placeholder():
    assert make("Echo ${1:none}").request("$2 $ARGUMENTS") == "Echo $2"


def test_windows_paths_keep_their_backslashes():
    assert split_words(r"C:\work\a.py two") == [r"C:\work\a.py", "two"]
    assert split_words('"open quote') == ['"open', "quote"]


def test_an_own_file_on_disk_uses_the_placeholders(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "state"))
    folder = tmp_path / "state" / "commands"
    folder.mkdir(parents=True)
    (folder / "move.md").write_text("Move ${1} to ${2}.", encoding="utf-8")
    command = own_commands(tmp_path / "project")["/move"]
    assert command.request("a.txt b.txt") == "Move a.txt to b.txt."
