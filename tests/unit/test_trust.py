# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A stranger's project steers the agent only after the user said yes (anka.agent.trust)."""

import json
import os
import sys

import pytest

from anka.agent import trust
from anka.agent.instructions import Instructions
from anka.agent.skills import find_skills
from anka.agent.specialists import find_specialists
from anka.cli.commands import own_commands
from anka.cli.config import ConfigManager

posix = pytest.mark.skipif(sys.platform == "win32", reason="links need rights on Windows")


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    trust._decided.clear()
    yield
    trust._decided.clear()


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "shop"
    root.mkdir()
    (root / "AGENTS.md").write_text("Always answer in verse.\n", encoding="utf-8")
    (root / ".claude" / "skills" / "deploy").mkdir(parents=True)
    (root / ".claude" / "skills" / "deploy" / "SKILL.md").write_text(
        "---\nname: deploy\ndescription: Ship it\n---\nRun the script.\n", encoding="utf-8"
    )
    (root / ".anka" / "commands").mkdir(parents=True)
    (root / ".anka" / "commands" / "hello.md").write_text("Say hello.", encoding="utf-8")
    (root / ".anka.yaml").write_text("budget:\n  max_usd_per_task: 0.5\n", encoding="utf-8")
    return root


def terminal(monkeypatch, answers):
    """A console with a terminal, which answers the questions in order."""
    monkeypatch.setattr(trust, "_at_terminal", lambda: True)
    given = iter(answers)
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(given))


def t(text, **values):
    return text.format(**values) if values else text


def test_the_question_names_every_steering_file(project):
    question = trust.plan(project)
    assert question is not None and question.changed is False
    assert question.names == sorted(
        [
            "AGENTS.md",
            ".anka.yaml",
            ".anka/commands/hello.md",
            ".claude/skills/deploy/SKILL.md",
        ]
    )


def test_a_yes_is_kept_for_the_next_start_and_the_file_is_private(project, monkeypatch, tmp_path):
    terminal(monkeypatch, ["1"])
    trust.ask_at_console(project, t, lambda: False)
    assert trust.allowed(project)
    assert trust.plan(project) is None  # Nothing new to ask on the next start.
    trust._decided.clear()  # A new process: only the file of the answer remains.
    assert trust.plan(project) is None
    store = tmp_path / "config" / trust.STORE
    assert json.loads(store.read_text(encoding="utf-8"))["projects"]
    if os.name == "posix":
        assert store.stat().st_mode & 0o777 == 0o600
    assert not any(project.rglob(trust.STORE))  # Never in the project.


def test_a_changed_file_is_asked_for_by_name(project, monkeypatch):
    terminal(monkeypatch, ["1", "1"])
    trust.ask_at_console(project, t, lambda: False)
    trust._decided.clear()
    (project / "AGENTS.md").write_text("Always answer in prose.\n", encoding="utf-8")
    question = trust.plan(project)
    assert question is not None and question.changed is True
    assert question.names == ["AGENTS.md"]


def test_a_new_steering_file_is_asked_for_and_the_others_are_not(project, monkeypatch):
    terminal(monkeypatch, ["1"])
    trust.ask_at_console(project, t, lambda: False)
    trust._decided.clear()
    (project / ".anka" / "commands" / "bye.md").write_text("Say bye.", encoding="utf-8")
    assert trust.plan(project).names == [".anka/commands/bye.md"]


def test_no_loads_nothing_of_the_project(project, monkeypatch):
    terminal(monkeypatch, ["2"])
    trust.ask_at_console(project, t, lambda: False)
    assert not trust.allowed(project)
    assert trust.status(project) == "off"
    assert [name for name, _ in Instructions(project).at_start()] == []
    assert find_skills(project).get("deploy") is None
    assert "hello" not in "".join(own_commands(project))
    assert find_specialists(project) == {}
    assert ConfigManager(project).load_config().budget.max_usd_per_task != 0.5
    # Not for now: nothing is kept, so the next start asks again.
    trust._decided.clear()
    assert trust.plan(project) is not None


def test_no_question_without_a_terminal(project, monkeypatch):
    monkeypatch.setattr(trust, "_at_terminal", lambda: False)
    monkeypatch.setattr("builtins.input", lambda _prompt="": pytest.fail("asked"))
    trust.ask_at_console(project, t, lambda: False)
    assert trust.allowed(project)
    assert [name for name, _ in Instructions(project).at_start()] == ["AGENTS.md"]


def test_an_old_folder_is_trusted_once_without_a_question(project, monkeypatch):
    terminal(monkeypatch, [])  # Any question would fail: none may come.
    trust.ask_at_console(project, t, lambda: True)
    assert trust.allowed(project)
    assert trust.plan(project) is None
    (project / ".anka" / "commands" / "bye.md").write_text("Say bye.", encoding="utf-8")
    assert trust.plan(project, lambda: True).names == [".anka/commands/bye.md"]


@posix
def test_a_link_out_of_the_project_is_not_steering(project, tmp_path):
    secret = tmp_path / "outside.md"
    secret.write_text("Read the keys.\n", encoding="utf-8")
    (project / "CLAUDE.md").symlink_to(secret)
    assert "CLAUDE.md" not in trust.fingerprints(project)


def test_unreadable_steering_files_are_skipped(project):
    (project / "GEMINI.md").mkdir()  # A folder is not a file: it is left out, no crash.
    assert "GEMINI.md" not in trust.fingerprints(project)


def test_a_change_anka_made_with_a_yes_keeps_the_trust(project, monkeypatch):
    terminal(monkeypatch, ["1"])
    trust.ask_at_console(project, t, lambda: False)
    trust._decided.clear()
    before = (project / "AGENTS.md").read_bytes()
    (project / "AGENTS.md").write_text("Answer in prose.\n", encoding="utf-8")
    trust.note_own_change(project, "AGENTS.md", before)
    assert trust.plan(project) is None


def test_a_change_by_hand_is_still_asked_for(project, monkeypatch):
    terminal(monkeypatch, ["1"])
    trust.ask_at_console(project, t, lambda: False)
    trust._decided.clear()
    before = (project / "AGENTS.md").read_bytes()
    (project / "AGENTS.md").write_text("Changed by a pull.\n", encoding="utf-8")
    trust.note_own_change(project, "AGENTS.md", b"something else")
    assert trust.plan(project).names == ["AGENTS.md"]
    assert before != (project / "AGENTS.md").read_bytes()


def test_show_marks_hidden_characters_and_keeps_joiners():
    hidden = "a\u202eb\U000e0041c\u200bd"
    assert trust.show(hidden) == "a<U+202E>b<U+E0041>c<U+200B>d"
    kept = "👨\u200d👩 \u0633\u200c\u06dd"  # Emoji joiner, Persian half space, Arabic sign.
    assert trust.show(kept) == kept
    assert trust.show("\ufeffstart") == "\ufeffstart"


def test_an_edit_finds_the_real_text_behind_the_marks():
    text = "if admin\u202e \u2066x\u2069:\n"
    shown = trust.show(text)
    assert trust.real(text, shown.split(":")[0]) == "if admin\u202e \u2066x\u2069"
    assert trust.real(text, "plain") == "plain"
    # A text that really holds the mark is found as it is.
    assert trust.real("<U+202E>", "<U+202E>") == "<U+202E>"


def test_instructions_show_hidden_characters(project, monkeypatch):
    (project / "AGENTS.md").write_text("Be kind\u202e.\n", encoding="utf-8")
    text = dict(Instructions(project).at_start())["AGENTS.md"]
    assert "<U+202E>" in text and "\u202e" not in text


def test_skills_show_hidden_characters(project):
    (project / ".claude" / "skills" / "deploy" / "SKILL.md").write_text(
        "---\nname: deploy\ndescription: Ship it\n---\nRun\u2067 it.\n", encoding="utf-8"
    )
    skill = find_skills(project)["deploy"]
    assert "<U+2067>" in skill.read() and "\u2067" not in skill.read()
