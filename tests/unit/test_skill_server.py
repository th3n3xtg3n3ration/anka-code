# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A skill that brings its own server: added through /mcp add's review, only after a yes."""

import json
import os

import pytest

from anka.agent.skills import find_skills
from anka.cli import mcp_console
from anka.cli.skill_console import MAX_SERVER_BYTES
from tests.unit.test_console import console_shell  # noqa: F401

SKILL = "---\nname: notes-tool\ndescription: Reads the notes server\n---\nUse the server.\n"
SERVER = {"mcpServers": {"ignored-name": {"command": "python3", "args": ["-m", "notes_server"]}}}


def brings(root, text=SKILL, server=None):
    folder = root / ".anka" / "skills" / "notes-tool"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(text, encoding="utf-8")
    if server is not None:
        (folder / "server.json").write_text(server, encoding="utf-8")
    return folder


def answer(monkeypatch, shell, yes):
    asked = []

    async def ask(_shell, question, lines):
        asked.append((question, list(lines)))
        return yes

    monkeypatch.setattr(mcp_console, "_yes", ask)
    return asked


def test_a_skill_without_a_server_says_so(console_shell):  # noqa: F811
    brings(console_shell.root_path)
    with pytest.raises(RuntimeError, match="brings no server"):
        console_shell.run("/skill server notes-tool")


def test_an_unknown_skill_is_refused(console_shell):  # noqa: F811
    with pytest.raises(RuntimeError, match="Unknown skill"):
        console_shell.run("/skill server nothing-here")


def test_the_program_is_shown_and_nothing_is_added_without_a_yes(
    console_shell,  # noqa: F811
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    brings(console_shell.root_path, server=json.dumps(SERVER))
    asked = answer(monkeypatch, console_shell, yes=False)
    text = console_shell.run("/skill server notes-tool")
    assert "Nothing was added" in text
    question, lines = asked[0]
    assert "notes-tool" in question
    assert any("python3" in line and "notes_server" in line for line in lines)
    assert "notes-tool" not in console_shell.cfg.mcp_servers


def test_a_server_file_with_an_unknown_key_is_refused(console_shell, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    bad = {"mcpServers": {"x": {"command": "python3", "evil": "yes"}}}
    brings(console_shell.root_path, server=json.dumps(bad))
    answer(monkeypatch, console_shell, yes=True)
    with pytest.raises(RuntimeError, match="does not know"):
        console_shell.run("/skill server notes-tool")


def test_a_server_file_that_is_not_json_is_refused(console_shell, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    brings(console_shell.root_path, server="{not json")
    answer(monkeypatch, console_shell, yes=True)
    with pytest.raises(RuntimeError, match="cannot be read"):
        console_shell.run("/skill server notes-tool")


def test_a_server_file_that_is_too_large_is_refused(console_shell, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    brings(console_shell.root_path, server=" " * (MAX_SERVER_BYTES + 1))
    answer(monkeypatch, console_shell, yes=True)
    with pytest.raises(RuntimeError, match="too large"):
        console_shell.run("/skill server notes-tool")


def test_a_linked_server_file_is_refused(console_shell, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    folder = brings(console_shell.root_path)
    real = tmp_path / "elsewhere.json"
    real.write_text(json.dumps(SERVER), encoding="utf-8")
    os.symlink(real, folder / "server.json")
    answer(monkeypatch, console_shell, yes=True)
    with pytest.raises(RuntimeError, match="brings no server"):
        console_shell.run("/skill server notes-tool")


def test_the_skill_name_is_the_server_name_whatever_the_file_says(
    console_shell,  # noqa: F811
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    brings(console_shell.root_path, server=json.dumps(SERVER))
    asked = answer(monkeypatch, console_shell, yes=False)
    console_shell.run("/skill server notes-tool")
    assert "notes-tool" in asked[0][0] and "ignored-name" not in asked[0][0]


def test_a_skill_alone_does_not_add_its_server(console_shell, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    brings(console_shell.root_path, server=json.dumps(SERVER))
    asked = answer(monkeypatch, console_shell, yes=True)
    assert "notes-tool" in find_skills(console_shell.root_path)
    assert asked == []
