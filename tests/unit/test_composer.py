# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Terminal composer behavior without launching an interactive terminal."""

from prompt_toolkit.completion import CompleteEvent
from prompt_toolkit.document import Document

from anka.cli.ui.composer import AnkaCompleter, ComposerState, InteractionMode


def _completion_texts(completer, text):
    return {
        completion.text
        for completion in completer.get_completions(
            Document(text=text, cursor_position=len(text)),
            CompleteEvent(completion_requested=True),
        )
    }


def test_one_key_cycles_through_every_way_of_handling_files():
    state = ComposerState(
        workspace_name="Anka-AI-OS",
        git_branch="main",
        model_name="openrouter/free",
        max_budget_usd=5.0,
    )

    assert state.mode == "ask"
    assert state.cycle_mode() == "auto"
    assert (state.interaction_mode, state.approval_mode) == (InteractionMode.ACT, "Autonomous")
    assert state.cycle_mode() == "plan"
    assert (state.interaction_mode, state.approval_mode) == (InteractionMode.PLAN, "Safe")
    assert state.cycle_mode() == "ask"


def test_completer_supports_commands_and_file_mentions():
    completer = AnkaCompleter(
        file_paths=("anka/cli/shell.py", "README.md"),
    )

    assert "/model" in _completion_texts(completer, "/mo")
    assert "anka/cli/shell.py" in _completion_texts(completer, "Review @shell")


def _entries(*names):
    from prompt_toolkit.completion import Completion

    return [Completion(name, start_position=-len(name)) for name in names]


def test_a_file_name_typed_in_full_sends_at_the_first_enter():
    from anka.cli.ui.composer import typed_names_a_file

    files = _entries("README.md", "README.md.bak")
    assert typed_names_a_file("@README.md", 10, files, 0)
    assert typed_names_a_file("@readme.md", 10, files, 0)  # Case does not matter.
    assert typed_names_a_file("fix @README.md", 14, files, 0)


def test_arrowing_to_another_entry_still_needs_its_enter():
    from anka.cli.ui.composer import typed_names_a_file

    files = _entries("README.md", "README.md.bak")
    assert not typed_names_a_file("@read", 5, files, 1)  # The arrowed entry is not typed yet.


def test_a_folder_does_not_send_so_the_name_goes_on_into_it():
    from anka.cli.ui.composer import typed_names_a_file

    folder = _entries("src/")
    assert not typed_names_a_file("@src", 4, folder, 0)


def test_a_command_keeps_its_own_rule():
    from anka.cli.ui.composer import typed_names_a_file

    assert not typed_names_a_file("/copy", 5, _entries("/copy"), 0)


def test_an_unfinished_word_does_not_send():
    from anka.cli.ui.composer import typed_names_a_file

    assert not typed_names_a_file("@READ", 5, _entries("README.md"), 0)
