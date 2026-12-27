# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Rules kept for the user to name: listed, loaded by name, never loaded by themselves."""

import os

import pytest

from anka.agent.named_rules import RuleError, load, named_rules
from tests.unit.test_console import console_shell  # noqa: F401


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    write(
        root / ".kiro" / "steering" / "manual.md",
        "---\ninclusion: manual\n---\nUse the API style.\n",
    )
    write(root / ".kiro" / "steering" / "always.md", "---\ninclusion: always\n---\nAlways on.\n")
    write(root / ".kiro" / "steering" / "auto.md", "---\ninclusion: auto\n---\nKiro decides.\n")
    write(
        root / ".cursor" / "rules" / "plain.mdc",
        "---\ndescription: only a description\n---\nPlain.\n",
    )
    write(root / ".cursor" / "rules" / "always.mdc", "---\nalwaysApply: true\n---\nAlways.\n")
    return root


def test_only_the_rules_that_wait_for_a_name_are_listed(project):
    names = [name for name, _path in named_rules(project)]
    assert names == [
        ".cursor/rules/plain.mdc",
        ".kiro/steering/auto.md",
        ".kiro/steering/manual.md",
    ]


def test_a_rule_is_loaded_by_its_name_with_its_text(project):
    name, text, shortened = load(project, ".kiro/steering/manual.md")
    assert name == ".kiro/steering/manual.md"
    assert "Use the API style." in text and not shortened


def test_an_always_rule_is_not_offered_to_be_named(project):
    with pytest.raises(RuleError, match="no rule"):
        load(project, ".kiro/steering/always.md")


def test_a_name_that_is_not_there_is_refused(project):
    with pytest.raises(RuleError):
        load(project, "../../etc/passwd")
    with pytest.raises(RuleError):
        load(project, "nothing.md")


def test_a_link_to_a_secret_or_outside_the_project_is_not_listed(project, tmp_path):
    outside = tmp_path / "private.md"
    outside.write_text("---\ninclusion: manual\n---\nsecret\n", encoding="utf-8")
    os.symlink(outside, project / ".kiro" / "steering" / "link.md")
    write(project / ".kiro" / "steering" / ".env.md", "---\ninclusion: manual\n---\nkey\n")
    names = [name for name, _path in named_rules(project)]
    assert ".kiro/steering/link.md" not in names
    assert ".kiro/steering/.env.md" not in names


def test_a_long_rule_is_shortened_and_says_so(project):
    write(
        project / ".kiro" / "steering" / "long.md", "---\ninclusion: manual\n---\n" + "x" * 50_000
    )
    _name, text, shortened = load(project, ".kiro/steering/long.md")
    assert shortened and len(text) < 50_000


def test_a_rule_with_no_front_matter_waits_for_a_name(project):
    write(project / ".windsurf" / "rules" / "plain.md", "Just text.\n")
    assert ".windsurf/rules/plain.md" in [name for name, _path in named_rules(project)]


def test_the_rule_command_lists_and_loads_into_the_conversation(console_shell):  # noqa: F811
    write(
        console_shell.root_path / ".kiro" / "steering" / "manual.md",
        "---\ninclusion: manual\n---\nUse tabs.\n",
    )
    assert "/rule <number>" in console_shell.run("/rule")
    with pytest.raises(RuntimeError, match="Send a request first"):
        console_shell.run("/rule 1")
    console_shell.agent.messages.append(_user_message())
    assert "Loaded: .kiro/steering/manual.md" in console_shell.run("/rule 1")
    told = [m for m in console_shell.agent.messages if "Use tabs." in str(m.content)]
    assert told and "reference text" in str(told[-1].content)


def _user_message():
    from anka.protocols.messages import AnkaMessage, MessageRole

    return AnkaMessage(MessageRole.USER, "hello")


def test_the_rule_command_refuses_a_number_that_is_not_listed(console_shell):  # noqa: F811
    with pytest.raises(RuntimeError, match="There is no rule 3"):
        console_shell.run("/rule 3")
