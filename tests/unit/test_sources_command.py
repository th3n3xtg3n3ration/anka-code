# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/sources: one list of the folders and pages the user added; /source and /folder still work."""

import pytest

from anka.agent import sources
from anka.cli.commands import COMMAND_LIST, COMMANDS
from tests.unit.test_console import choosing, console_shell  # noqa: F401
from tests.unit.test_web_sources import Stand_in  # noqa: F401


@pytest.fixture
def notes(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    folder = tmp_path / "notes"
    folder.mkdir()
    (folder / "plan.md").write_text("Invoice 42 is due\n", encoding="utf-8")
    return folder


def test_one_command_lists_adds_finds_and_removes_both(console_shell, notes, monkeypatch):  # noqa: F811
    stand = Stand_in("Invoice 42 is due in the page\n")
    monkeypatch.setattr(sources, "_fetch", stand)
    choosing(monkeypatch, console_shell, "yes")
    assert "No folder or web page is added" in console_shell.run("/sources")
    assert "Searched from now on" in console_shell.run(f"/sources add {notes}")
    assert "Kept:" in console_shell.run("/sources add https://example.com/inv")
    listed = console_shell.run("/sources")
    # A long path wraps in the console; the numbers and the page are on their own lines.
    assert str(notes) in listed.replace("\n", "") and "  2  https://example.com/inv" in listed
    assert "Invoice 42" in console_shell.run("/sources find invoice 42")
    assert "No longer searched" in console_shell.run("/sources remove 1")
    assert "No longer kept" in console_shell.run("/sources remove 1")
    assert "No folder or web page is added" in console_shell.run("/sources")


def test_remove_and_update_use_one_numbering(console_shell, notes, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sources, "_fetch", Stand_in())
    choosing(monkeypatch, console_shell, "yes", "yes")
    console_shell.run(f"/sources add {notes}")
    console_shell.run("/sources add https://example.com/inv")
    with pytest.raises(RuntimeError, match="is a folder"):
        console_shell.run("/sources update 1")
    assert "Read again" in console_shell.run("/sources update 2")
    with pytest.raises(RuntimeError, match="There is no source 3"):
        console_shell.run("/sources remove 3")


def test_a_web_address_asks_before_it_is_fetched(console_shell, notes, monkeypatch):  # noqa: F811
    stand = Stand_in()
    monkeypatch.setattr(sources, "_fetch", stand)
    choosing(monkeypatch, console_shell, "no")
    console_shell.run("/sources add https://example.com/inv")
    assert stand.calls == []


def test_the_old_names_still_work_with_their_own_numbers(console_shell, notes):  # noqa: F811
    assert "Searched from now on" in console_shell.run(f"/folder add {notes}")
    assert "Invoice 42" in console_shell.run("/folder find invoice")
    assert "No longer searched" in console_shell.run("/folder remove 1")


def test_the_usage_is_said_for_a_wrong_action(console_shell):  # noqa: F811
    with pytest.raises(RuntimeError, match="Usage"):
        console_shell.run("/sources sing")
    with pytest.raises(RuntimeError, match="Usage"):
        console_shell.run("/sources find")


def test_the_list_shows_one_sources_command_and_no_separate_two(console_shell):  # noqa: F811
    names = [command.name for command in COMMAND_LIST]
    assert "/sources" in names and "/forget" in names
    assert "/source" not in names and "/folder" not in names
    assert "/source" in COMMANDS and "/folder" in COMMANDS


def test_forget_asks_which_note_when_not_clear(console_shell, monkeypatch):  # noqa: F811
    console_shell.run("/memory add the invoice is always net")
    console_shell.run("/memory add the cart total includes tax")
    choosing(monkeypatch, console_shell, "2")
    console_shell.run("/forget that")
    assert "the cart total includes tax" not in console_shell.run("/memory")


def test_forget_with_words_that_name_one_note_needs_no_question(console_shell):  # noqa: F811
    console_shell.run("/memory add the invoice is always net")
    console_shell.run("/memory add the cart total includes tax")
    console_shell.run("/forget cart total")
    listed = console_shell.run("/memory")
    assert "cart total" not in listed and "invoice is always net" in listed


def test_about_me_lists_only_the_notes_about_the_user(console_shell):  # noqa: F811
    assert "No note about you yet" in console_shell.run("/memory about")
    console_shell.run("/memory personal I like short answers")
    listed = console_shell.run("/memory about")
    assert "I like short answers" in listed
    assert "Invoice" not in listed


def test_forget_asks_when_the_words_name_several_notes(console_shell, monkeypatch):  # noqa: F811
    console_shell.run("/memory add the invoice is net of tax")
    console_shell.run("/memory add the invoice is due monthly")
    choosing(monkeypatch, console_shell, "2")
    console_shell.run("/forget invoice")
    listed = console_shell.run("/memory")
    assert "net of tax" in listed and "due monthly" not in listed


def test_forgetting_a_note_about_the_user_asks_first(console_shell, monkeypatch):  # noqa: F811
    console_shell.run("/memory personal I like short answers")
    choosing(monkeypatch, console_shell, "")  # No: the note stays
    console_shell.run("/forget short answers")
    assert "I like short answers" in console_shell.run("/memory about")
    choosing(monkeypatch, console_shell, "yes")
    console_shell.run("/forget short answers")
    assert "No note about you yet" in console_shell.run("/memory about")
