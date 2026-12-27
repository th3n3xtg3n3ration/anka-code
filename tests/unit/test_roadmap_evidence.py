# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Small real checks for features the roadmap says are built: editor, browser, skill from git, suggestion, commit."""

import asyncio
import stat
import subprocess
import sys
from types import SimpleNamespace

import pytest
from prompt_toolkit.buffer import Buffer

from anka.agent import skill_install, skill_writer
from anka.agent.pages import find_browser
from anka.cli import keys_console, skill_console
from anka.cli.shell import COMMIT_REQUEST
from tests.unit.test_console import console_shell  # noqa: F401


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in editor is a shell script")
def test_ctrl_g_opens_the_editor_and_its_text_comes_back(tmp_path, monkeypatch):
    script = tmp_path / "editor.sh"
    script.write_text('#!/bin/sh\nprintf " written by the editor" >> "$1"\n', encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("EDITOR", str(script))
    assert keys_console.key_for({}, "editor") == "c-g"

    async def main():
        buffer = Buffer()
        buffer.text = "start"
        await buffer.open_in_editor()
        return buffer.text

    assert asyncio.run(main()) == "start written by the editor"


def test_the_user_names_the_browser_and_a_missing_one_is_not_used(tmp_path):
    browser = tmp_path / "chrome"
    browser.write_text("", encoding="utf-8")
    assert find_browser(str(browser)) == str(browser)
    assert find_browser(str(tmp_path / "missing")) is None


def test_one_skill_from_a_local_git_folder_is_added_whole(tmp_path):
    repo = tmp_path / "repo"
    skill = repo / "skills" / "release"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: release-notes\ndescription: Write the release notes\n---\nSteps.\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    skills_root = tmp_path / "config" / "skills"
    proposal = skill_install.prepare(skill, skills_root, existing=[])
    target = skill_install.install(proposal)
    assert (target / "SKILL.md").exists()
    assert ".git" not in {path.split("/")[0] for path in proposal.files}


def test_a_proposed_skill_is_offered_once_a_day(console_shell, tmp_path, monkeypatch):  # noqa: F811
    (tmp_path / "config").mkdir()
    monkeypatch.setattr(skill_console, "config_root", lambda: tmp_path / "config")
    monkeypatch.setattr(skill_writer, "failed_commands", lambda messages: 3)
    console_shell.cfg.suggest_skills = True
    console_shell.agent.private = None
    report = SimpleNamespace(status="done")
    skill_console.suggest(console_shell, report)
    skill_console.suggest(console_shell, report)
    assert console_shell.console.file.getvalue().count("/skill new") == 1


def test_commit_sends_the_commit_request_to_the_model(console_shell, monkeypatch):  # noqa: F811
    sent = []

    async def fake_run(text):
        sent.append(text)

    monkeypatch.setattr(console_shell, "_run_agent", fake_run)
    subprocess.run(["git", "init", "-q"], check=True)
    (console_shell.root_path / "notes.txt").write_text("a change\n", encoding="utf-8")
    asyncio.run(console_shell._command_commit("fix the notes"))
    assert sent == [COMMIT_REQUEST + "\nHint: fix the notes"]
