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
