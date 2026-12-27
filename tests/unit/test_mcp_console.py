# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/mcp add, list, remove and restart, and the questions a server asks the user."""

import asyncio
import json
import shlex
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from anka.agent import mcp_known
from anka.agent.mcp import McpHub, elicitation_fields
from anka.cli import mcp_console
from anka.cli import settings as file_settings
from anka.cli.config.manager import McpServerConfig
from tests.unit.test_console import console_shell  # noqa: F401

ASK = str(Path(__file__).parent.parent / "mcp_ask_server.py")


def ask_config(**options):
    return McpServerConfig(command=sys.executable, args=[ASK], **options)


@pytest.fixture
def shell(console_shell, tmp_path, monkeypatch):  # noqa: F811
    """The real console, with its own settings file, and a screen that answers as told."""
    console_shell.config_mgr.global_config_path = tmp_path / "anka.yaml"
    console_shell.answers = []

    async def choose(title, options, selected=None, on_move=lambda _value: None):
        console_shell.asked.append(title)
        return console_shell.answers.pop(0) if console_shell.answers else ""

    async def typed(title):
        console_shell.asked.append(title)
        return console_shell.answers.pop(0) if console_shell.answers else ""

    console_shell.asked = []
    monkeypatch.setattr(console_shell.screen, "choose_async", choose)
    monkeypatch.setattr(console_shell.screen, "ask_reason", typed)
    return console_shell


def python_command(*words):
    return " ".join(shlex.quote(word) for word in (sys.executable, ASK, *words))


# Questions from a server: the user answers, and a secret is never asked for ---------------


async def test_a_question_is_answered_and_the_answer_goes_back(tmp_path):
    asked = []

    async def ask(server, text, fields):
        asked.append((server, text, [item["name"] for item in fields]))
        return {"name": "Ada", "colour": "red"}

    hub = McpHub({"ask": ask_config()}, tmp_path)
    hub.ask = ask
    await hub.start()
    try:
        result = await hub.call("mcp__ask__ask", {})
        assert json.loads(result.text) == {
            "action": "accept",
            "content": {"name": "Ada", "colour": "red"},
        }
        assert asked == [("ask", "Who are you?", ["name", "colour"])]
    finally:
        await hub.close()


async def test_a_secret_is_refused_without_asking_the_user(tmp_path):
    asked = []

    async def ask(server, text, fields):
        asked.append(fields)  # Only the note of the refusal reaches the user: no field is asked.
        return {}

    hub = McpHub({"ask": ask_config()}, tmp_path)
    hub.ask = ask
    await hub.start()
    try:
        result = await hub.call("mcp__ask__secret", {})
        assert json.loads(result.text) == {"action": "decline"} and asked == [[]]
    finally:
        await hub.close()


async def test_nobody_to_answer_means_no(tmp_path):
    hub = McpHub({"ask": ask_config()}, tmp_path)
    await hub.start()
    try:
        assert (await hub.call("mcp__ask__ask", {})).text == '{"action": "decline"}'
    finally:
        await hub.close()


async def test_waiting_for_the_user_does_not_use_up_the_call_time(tmp_path):
    release = asyncio.Event()

    async def ask(server, text, fields):
        await release.wait()
        return {"name": "Ada"}

    hub = McpHub({"ask": ask_config(call_seconds=0.5)}, tmp_path)
    hub.ask = ask
    await hub.start()
    try:
        call = asyncio.ensure_future(hub.call("mcp__ask__ask", {}))
        await asyncio.sleep(1.5)  # Longer than the call's time limit, while the user is asked.
        release.set()
        assert '"name": "Ada"' in (await call).text
    finally:
        await hub.close()


def test_only_flat_forms_without_secrets_are_asked():
    fields, problem = elicitation_fields(
        {"type": "object", "properties": {"name": {"type": "string"}, "n": {"type": "integer"}}}
    )
    assert problem == "" and [item["name"] for item in fields] == ["name", "n"]
    assert (
        elicitation_fields({"type": "object", "properties": {"choice": {"enum": ["a", "b"]}}})[1]
        == ""
    )
    for name in ("password", "api_key", "access_token", "client_secret", "pin"):
        assert elicitation_fields({"properties": {name: {"type": "string"}}})[1]
    nested = {"properties": {"where": {"type": "object"}}}
    assert elicitation_fields(nested)[1] and elicitation_fields(None)[1]
    assert elicitation_fields({"properties": {}})[1]


async def test_the_console_answers_each_field_or_says_no(shell):
    answer = mcp_console.answerer(shell)
    shell.answers = ["yes", "Ada", "red"]
    assert await answer(
        "ask",
        "Who?",
        elicitation_fields(
            {"properties": {"name": {"type": "string"}, "colour": {"enum": ["red", "blue"]}}}
        )[0],
    ) == {"name": "Ada", "colour": "red"}
    shell.answers = [""]
    assert (
        await answer(
            "ask",
            "Who?",
            [{"name": "x", "kind": "string", "choices": [], "required": False, "description": ""}],
        )
        == "decline"
    )
    shell.answers = ["yes", ""]
    assert (
        await answer(
            "ask",
            "Who?",
            [{"name": "x", "kind": "string", "choices": [], "required": True, "description": ""}],
        )
        == "cancel"
    )


# Adding from a sentence or a pasted command ----------------------------------------------------


async def test_a_pasted_command_is_added_after_yes_and_only_its_lines_change(shell):
    path = shell.config_mgr.global_config_path
    path.write_text("effort: high\n", encoding="utf-8")
    shell.answers = ["yes"]
    await shell.handle(f"/mcp add --as ask {python_command()}")
    text = path.read_text(encoding="utf-8")
    assert text.startswith("effort: high\n") and "mcp_servers:" in text
    assert sorted(shell.mcp.listed) == ["mcp__ask__ask", "mcp__ask__secret"]
    assert shell.mcp.server("ask").running
    assert "ask" in shell.cfg.mcp_servers
    await shell.mcp.close()


async def test_nothing_is_added_without_a_yes(shell):
    shell.answers = [""]
    await shell.handle(f"/mcp add --as ask {python_command()}")
    assert not shell.config_mgr.global_config_path.exists()
    assert shell.mcp.server("ask") is None


async def test_a_key_is_refused_and_never_written(shell):
    shell.answers = ["yes"]
    line = "claude mcp add --env GITHUB_TOKEN=ghp_abcdef1234567890xyz demo -- python server.py"
    with pytest.raises(RuntimeError) as refused:
        await mcp_console.command(shell, f"add {line}")
    assert "ghp_abcdef" not in str(refused.value)
    assert not shell.config_mgr.global_config_path.exists()


async def test_a_variable_name_is_written_instead_of_a_key(shell):
    line = f"claude mcp add --env GITHUB_TOKEN=${{GITHUB_TOKEN}} --as demo -- {python_command()}"
    shell.answers = ["yes"]
    await mcp_console.command(shell, f"add {line}")
    text = shell.config_mgr.global_config_path.read_text(encoding="utf-8")
    assert "${GITHUB_TOKEN}" in text
    await shell.mcp.close()


async def test_a_name_that_is_taken_is_refused(shell):
    shell.answers = ["yes"]
    await shell.handle(f"/mcp add --as ask {python_command()}")
    with pytest.raises(RuntimeError, match="already"):
        await mcp_console.command(shell, f"add --as ask {python_command()}")
    await shell.mcp.close()


async def test_plain_words_are_not_made_into_a_server(shell):
    with pytest.raises(RuntimeError, match="did not understand"):
        await mcp_console.command(shell, "add make me a server for my notes")
    assert not shell.config_mgr.global_config_path.exists()


def test_a_known_name_takes_only_its_folders(tmp_path):
    draft = mcp_console.parse("filesystem " + str(tmp_path), tmp_path)
    assert draft.name == "filesystem" and draft.args[-1] == str(tmp_path)
    with pytest.raises(RuntimeError, match="Name a folder"):
        mcp_console.parse("filesystem", tmp_path)
    with pytest.raises(RuntimeError, match="takes no words"):
        mcp_console.parse("memory please", tmp_path)


def test_the_forms_of_a_pasted_server_are_read_by_rules(tmp_path):
    json_block = '{"mcpServers": {"notes": {"command": "npx", "args": ["-y", "x"]}}}'
    draft = mcp_console.parse(json_block, tmp_path)
    assert (draft.name, draft.command, draft.args) == ("notes", "npx", ["-y", "x"])
    draft = mcp_console.parse(
        "claude mcp add --transport http docs https://mcp.example.com/mcp", tmp_path
    )
    assert (draft.name, draft.url) == ("docs", "https://mcp.example.com/mcp")
    draft = mcp_console.parse("https://mcp.example.com/mcp", tmp_path)
    assert draft.name == "example" and draft.url == "https://mcp.example.com/mcp"
    with pytest.raises(RuntimeError, match="one server at a time"):
        mcp_console.parse(
            '{"mcpServers": {"a": {"url": "https://x.example"}, "b": {"url": "https://y.example"}}}',
            tmp_path,
        )


@pytest.mark.parametrize(
    "value",
    [
        "--port=8080",
        "/Users/me/projects/server-2026-final",
        "@modelcontextprotocol/server-filesystem",
        "--verbose",
        "https://example.com/mcp",
        "INFO",
        "mcp-server-git",
        "some-very-long-package-name-with-no-digits",
        "1234567890123456789012345",
        "${GITHUB_TOKEN}",
    ],
)
def test_everyday_values_are_not_taken_for_keys(value):
    assert not mcp_console.looks_like_key(value)
    draft = mcp_console.Draft(name="x", command="npx", args=[value], env={"DEBUG": value})
    mcp_console._check_keys(draft)


def test_a_key_by_its_shape_or_its_variable_name_is_refused():
    assert mcp_console.looks_like_key("ghp_abcdef1234567890xyz")
    with pytest.raises(RuntimeError, match="looks like a key"):
        mcp_console._check_keys(mcp_console.Draft(name="x", command="npx", env={"API_KEY": "abc"}))
    with pytest.raises(RuntimeError, match="holds a key"):
        mcp_console._check_keys(mcp_console.Draft(name="x", url="https://x.example/mcp?token=abc"))


# Settings: only the server's own lines change --------------------------------------------------


def test_the_settings_file_keeps_every_line_the_user_wrote(tmp_path):
    path = tmp_path / "anka.yaml"
    hand = 'effort: high\nmcp_servers:\n  issues:\n    command: npx\n    args: ["-y", "x"]\n'
    path.write_text(hand, encoding="utf-8")
    before, after = file_settings.plan_server(path, "docs", {"url": "https://example.com/mcp"})
    assert after.startswith(hand) and after.endswith("  docs:\n    url: https://example.com/mcp\n")
    path.write_text("effort: high\n", encoding="utf-8")
    _before, after = file_settings.plan_server(path, "demo", {"command": "x"})
    assert after.startswith("effort: high\nmcp_servers:\n  demo:\n    command: x\n")
    path.write_text("mcp_servers: {}\n", encoding="utf-8")
    _before, after = file_settings.plan_server(path, "demo", {"command": "x"})
    assert after.startswith("mcp_servers:\n  demo:\n")


def test_a_removed_server_leaves_the_others_and_an_empty_block_goes(tmp_path):
    path = tmp_path / "anka.yaml"
    both = (
        "effort: high\nmcp_servers:\n  issues:\n    command: npx\n"
        '    args: ["-y", "x"]\n  docs:\n    url: https://example.com/mcp\n'
    )
    path.write_text(both, encoding="utf-8")
    _before, after = file_settings.plan_server(path, "docs", None)
    assert (
        after == 'effort: high\nmcp_servers:\n  issues:\n    command: npx\n    args: ["-y", "x"]\n'
    )
    path.write_text(after, encoding="utf-8")
    _before, after = file_settings.plan_server(path, "issues", None)
    assert after == "effort: high\n"


def test_a_settings_file_that_cannot_be_changed_safely_is_refused(tmp_path):
    path = tmp_path / "anka.yaml"
    path.write_text("mcp_servers: [1]\n", encoding="utf-8")
    with pytest.raises(file_settings.SettingsError):
        file_settings.plan_server(path, "demo", {"command": "x"})
    path.write_text("effort: high\n", encoding="utf-8")
    with pytest.raises(file_settings.SettingsError, match="not valid"):
        file_settings.plan_server(path, "demo", {"command": "x", "url": "https://x.example"})


# Lists, removal and restart ---------------------------------------------------------------------


async def test_the_built_in_list_says_who_makes_each_server(shell):
    await mcp_console.command(shell, "list")
    text = shell.console.file.getvalue()
    assert "made by others" in text.lower() or "Servers made by others" in text
    for entry in mcp_known.KNOWN:
        assert entry.name in text


async def test_one_server_is_removed_and_restarted_alone(shell):
    shell.answers = ["yes", "yes"]
    await shell.handle(f"/mcp add --as ask {python_command()}")
    assert await mcp_console.command(shell, "restart ask")
    assert shell.mcp.server("ask").running
    await mcp_console.command(shell, "remove ask")
    assert "ask" not in shell.cfg.mcp_servers and shell.mcp.server("ask") is None
    assert shell.config_mgr.global_config_path.read_text(encoding="utf-8").strip() in (
        "",
        "{}",
        "mcp_servers: {}",
    )
    await shell.mcp.close()


async def test_other_mcp_forms_stay_as_they_were(shell):
    assert await mcp_console.command(shell, "") is False
    assert await mcp_console.command(shell, "restart") is False
    with pytest.raises(RuntimeError, match="Usage"):
        await mcp_console.command(shell, "list please")


@pytest.mark.parametrize(
    "args",
    [
        ["-y", "x", "--token=abc123"],
        ["-y", "x", "--api-key", "abc"],
        ["x", "postgres://me:hunter2secret@db.example/app"],
    ],
)
def test_a_key_among_the_arguments_is_never_kept(args):
    with pytest.raises(RuntimeError):
        mcp_console._check_keys(mcp_console.Draft(name="x", command="npx", args=args))


def test_a_variable_among_the_arguments_is_fine():
    draft = mcp_console.Draft(name="x", command="npx", args=["--token", "${TOKEN}", "--key=${K}"])
    mcp_console._check_keys(draft)


def test_a_windows_path_keeps_its_backslashes(monkeypatch):
    monkeypatch.setattr(mcp_console.os, "name", "nt")
    assert mcp_console._words(r'"C:\My Tools\x.exe" --root C:\src') == [
        r"C:\My Tools\x.exe",
        "--root",
        r"C:\src",
    ]


def test_a_server_is_added_to_a_file_with_comments_and_every_line_stays(tmp_path):
    path = tmp_path / "anka.yaml"
    before = "# mine\nmodel: a/b  # the good one\nmcp_servers:\n  old:\n    command: x\n"
    path.write_text(before, encoding="utf-8")
    _old, after = file_settings.plan_server(path, "new", {"command": "npx", "args": ["y"]})
    assert after.startswith(before)
    path.write_text(after, encoding="utf-8")
    assert file_settings.plan_server(path, "new", None)[1] == before


def test_a_block_with_another_indent_is_left_to_the_user(tmp_path):
    path = tmp_path / "anka.yaml"
    path.write_text("mcp_servers:\n    old:\n        command: x\n", encoding="utf-8")
    with pytest.raises(file_settings.SettingsError):
        file_settings.plan_server(path, "new", {"command": "npx"})


def test_the_cloud_of_the_user_is_added_by_its_name(tmp_path):
    draft = mcp_console.parse("lagari", tmp_path)
    kept = draft.settings()
    assert (kept["command"], kept["args"]) == ("lagari", ["mcp"])
    assert kept["env"] == {"LAGARI_TOKEN": "${LAGARI_TOKEN}"}
    assert "plan" not in kept["reads"] and "state" in kept["reads"]
    assert any("without a question" in line for line in mcp_console._shown(draft, tmp_path))


def test_the_answerer_is_made_before_any_loop_runs():
    """The console is built before its loop, and each request may run in a new one."""
    asyncio.run(asyncio.sleep(0))  # Afterwards Python 3.9 has no loop to offer.
    said = []
    shell = SimpleNamespace(
        console=SimpleNamespace(print=lambda *words, **more: said.append(words))
    )
    answer = mcp_console.answerer(shell)
    for _ in range(2):
        assert asyncio.run(answer("files", "Ready?", [])) == "decline"
    assert len(said) == 4


def test_a_name_before_the_command_is_the_name(tmp_path):
    draft = mcp_console.parse("echo npx -y @example/echo-server", tmp_path)
    assert draft.name == "echo"
    assert "npx" in str(draft) and mcp_console.parse("npx -y foo", tmp_path).name != "npx -y"
