# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/context: where the tokens of the next request go."""

from anka.agent import context_view
from anka.cli.commands import resolve_command
from tests.unit.test_console import console_shell  # noqa: F401


def test_context_is_its_own_command_not_an_alias_of_usage():
    assert resolve_command("/context").name == "/context"


def test_context_names_each_part_and_says_it_is_an_estimate(console_shell):  # noqa: F811
    text = console_shell.run("/context")
    for part in ("System prompt", "Skills", "Tools", "MCP tools", "Conversation"):
        assert part in text
    assert "Total (estimate)" in text
    assert "Estimate:" in text


def test_context_names_the_instruction_files(console_shell):  # noqa: F811
    (console_shell.root_path / "AGENTS.md").write_text("Use tabs.\n", encoding="utf-8")
    assert "AGENTS.md" in console_shell.run("/context")


def test_the_parts_add_up_to_the_total(console_shell):  # noqa: F811
    parts = context_view.split(console_shell.agent)
    assert parts.total == (
        parts.system
        + sum(tokens for _name, tokens in parts.instructions)
        + parts.skills
        + parts.tools
        + parts.mcp
        + parts.conversation
    )
    assert parts.tools > 0
    assert parts.system >= 0


def test_context_does_not_change_the_conversation(console_shell):  # noqa: F811
    before = list(console_shell.agent.messages)
    console_shell.run("/context")
    assert console_shell.agent.messages == before
