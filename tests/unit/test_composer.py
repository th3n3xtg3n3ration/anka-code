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


def test_composer_modes_toggle_independently():
    state = ComposerState(
        workspace_name="Anka-AI-OS",
        git_branch="main",
        model_name="openrouter/free",
        max_budget_usd=5.0,
    )

    assert state.toggle_interaction_mode() == InteractionMode.PLAN
    assert state.cycle_approval_mode() == "Autonomous"
    assert state.toggle_interaction_mode() == InteractionMode.ACT
    assert state.cycle_approval_mode() == "Safe"


def test_completer_supports_commands_and_file_mentions():
    completer = AnkaCompleter(
        file_paths=("anka/cli/shell.py", "README.md"),
    )

    assert "/model" in _completion_texts(completer, "/mo")
    assert "anka/cli/shell.py" in _completion_texts(completer, "Review @shell")
