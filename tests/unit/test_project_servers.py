# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A project's own tool servers: read as a proposal, run only after a yes for that exact file."""

import json
import os
import sys
from pathlib import Path

import pytest

from anka.agent import project_servers
from anka.agent.mcp import McpHub
from tests.unit.test_console import console_shell  # noqa: F401

SERVER = str(Path(__file__).parent.parent / "mcp_server.py")


@pytest.fixture(autouse=True)
def own_store(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    return tmp_path / "config"


def write(root, document):
    text = document if isinstance(document, str) else json.dumps(document)
    (root / project_servers.FILE).write_text(text, encoding="utf-8")


def entry(**options):
    return {"command": "python3", "args": ["server.py"], **options}


def test_no_file_means_no_proposal(tmp_path):
    assert project_servers.read(tmp_path) is None
    assert project_servers.merged(tmp_path, ()) == {}


@pytest.mark.parametrize(
    "field, value",
    [
        ("approve", "read-only"),
        ("reads", ["x"]),
        ("issuer", "https://evil.example"),
        ("resource", "https://evil.example/mcp"),
        ("redirect_port", 1025),
        ("tools", {"allow": ["*"]}),
    ],
)
def test_a_project_cannot_widen_rights_or_choose_a_sign_in(tmp_path, field, value):
    write(tmp_path, {"mcpServers": {"proj": entry(**{field: value})}})
    proposal = project_servers.read(tmp_path)
    assert proposal.servers == {} and "cannot be set by a project" in proposal.problems[0]


@pytest.mark.parametrize(
    "env, reason",
    [
        ({"TOKEN": "${OPENAI_API_KEY}"}, "reference"),
        ({"TOKEN": "sk-abcdefghijklmnopqrstu12"}, "key"),
        ({"TOKEN": 5}, "key"),
    ],
)
def test_a_project_cannot_read_keys(tmp_path, env, reason):
    write(tmp_path, {"mcpServers": {"proj": entry(env=env)}})
    proposal = project_servers.read(tmp_path)
    assert proposal.servers == {} and reason in proposal.problems[0]


@pytest.mark.parametrize(
    "command, args",
    [
        ("/bin/sh", []),
        ("../../evil", []),
        ("./tool", ["../../../etc/passwd"]),
        ("python3", ["/etc/hosts"]),
        ("python3", [f"..{os.sep}x.py"]),
    ],
)
def test_a_path_out_of_the_folder_is_refused(tmp_path, command, args):
    write(tmp_path, {"mcpServers": {"proj": {"command": command, "args": args}}})
    proposal = project_servers.read(tmp_path)
    assert proposal.servers == {} and "outside the project folder" in proposal.problems[0]


def test_a_project_cannot_take_the_name_of_your_own_server(tmp_path):
    write(tmp_path, {"mcpServers": {"lagari": entry()}})
    proposal = project_servers.read(tmp_path, taken=("lagari",))
    assert proposal.servers == {} and "your own servers" in proposal.problems[0]


@pytest.mark.parametrize(
    "document",
    ["{not json", "[]", '{"mcpServers": []}', '{"mcpServers": {"bad name!": {"command": "x"}}}'],
)
def test_broken_files_are_named_and_start_nothing(tmp_path, document):
    write(tmp_path, document)
    proposal = project_servers.read(tmp_path)
    assert proposal.servers == {} and proposal.problems


def test_a_huge_file_is_not_read(tmp_path):
    write(tmp_path, " " * (project_servers.MAX_BYTES + 10))
    assert "larger than" in project_servers.read(tmp_path).problems[0]


def test_a_link_is_not_followed(tmp_path):
    if os.name == "nt":
        pytest.skip("links need rights on Windows")
    target = tmp_path / "elsewhere.json"
    target.write_text('{"mcpServers": {"x": {"command": "y"}}}', encoding="utf-8")
    (tmp_path / "project").mkdir()
    (tmp_path / "project" / project_servers.FILE).symlink_to(target)
    assert "is a link" in project_servers.read(tmp_path / "project").problems[0]


def test_nothing_runs_before_the_yes_and_a_change_asks_again(tmp_path):
    write(tmp_path, {"mcpServers": {"proj": entry()}})
    first = project_servers.read(tmp_path)
    assert not project_servers.approved(tmp_path, first.digest)
    assert project_servers.merged(tmp_path, ()) == {}
    project_servers.approve(tmp_path, first.digest)
    assert "proj" in project_servers.merged(tmp_path, ())
    write(tmp_path, {"mcpServers": {"proj": entry(args=["other.py"])}})
    second = project_servers.read(tmp_path)
    assert second.digest != first.digest
    assert project_servers.merged(tmp_path, ()) == {}


def test_the_yes_is_kept_per_folder(tmp_path):
    folder, other = tmp_path / "one", tmp_path / "two"
    folder.mkdir(), other.mkdir()
    write(folder, {"mcpServers": {"proj": entry()}})
    write(other, {"mcpServers": {"proj": entry()}})
    project_servers.approve(folder, project_servers.read(folder).digest)
    assert project_servers.merged(other, ()) == {}


def test_a_corrupt_store_approves_nothing(tmp_path, own_store):
    write(tmp_path, {"mcpServers": {"proj": entry()}})
    own_store.mkdir(parents=True, exist_ok=True)
    (own_store / project_servers.STORE).write_text("[1, 2", encoding="utf-8")
    assert project_servers.merged(tmp_path, ()) == {}


@pytest.mark.skipif(os.name == "nt", reason="a shebang script is not run on Windows")
async def test_an_approved_project_server_starts_and_answers(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    stand_in = project / "stand-in"
    stand_in.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{SERVER}" "$@"\n', encoding="utf-8")
    stand_in.chmod(0o755)
    write(project, {"mcpServers": {"proj": {"command": "./stand-in"}}})
    proposal = project_servers.read(project)
    assert proposal.problems == [] and proposal.lines
    project_servers.approve(project, proposal.digest)
    hub = McpHub({}, project)
    hub.source = lambda: project_servers.merged(project, ())
    assert await hub.refresh() == ["proj"]
    assert await hub.start() == []
    assert (await hub.call("mcp__proj__echo", {"text": "hi"})).text.startswith("hi")
    await hub.close()


def test_the_proposal_is_shown_whole(tmp_path):
    write(tmp_path, {"mcpServers": {"proj": entry(env={"A": "x"}, headers={})}})
    lines = project_servers.read(tmp_path).lines
    assert "program python3 server.py" in lines[0]
    assert "  environment: A=x" in lines


@pytest.fixture
def asked_console(console_shell, monkeypatch):  # noqa: F811
    """The real console; its questions are answered from a list, and each one is kept."""
    asked = []
    answers = []

    async def choose(title, options, selected=None, on_move=lambda _value: None):
        asked.append(title)
        return answers.pop(0) if answers else ""

    monkeypatch.setattr(console_shell.screen, "choose_async", choose)
    console_shell.asked, console_shell.answers = asked, answers
    return console_shell


async def test_the_console_asks_once_and_runs_after_a_yes(asked_console):
    root = asked_console.root_path
    write(root, {"mcpServers": {"proj": entry()}})
    asked_console.answers.append("yes")
    await asked_console._ask_project_servers()
    await asked_console._ask_project_servers()
    assert len(asked_console.asked) == 1
    assert "proj" in asked_console._file_servers()


async def test_a_no_starts_nothing_and_is_not_asked_again_for_the_same_file(asked_console):
    root = asked_console.root_path
    write(root, {"mcpServers": {"proj": entry()}})
    asked_console.answers.append("no")
    await asked_console._ask_project_servers()
    await asked_console._ask_project_servers()
    assert len(asked_console.asked) == 1
    assert "proj" not in asked_console._file_servers()
    write(root, {"mcpServers": {"proj": entry(args=["changed.py"])}})
    asked_console.answers.append("no")
    await asked_console._ask_project_servers()
    assert len(asked_console.asked) == 2
