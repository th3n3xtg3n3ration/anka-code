# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""MCP prompts as console commands: what a server sends is data, never a command."""

import asyncio
import base64
import sys
from pathlib import Path

import pytest
from prompt_toolkit.document import Document

from anka.agent.engine import TurnReport
from anka.agent.mcp import PROMPT_CHARS, McpError, McpHub, McpPrompt, prompt_arguments
from anka.cli.config.manager import McpServerConfig
from anka.cli.ui.composer import AnkaCompleter
from tests.unit.test_console import console_shell, requests  # noqa: F401

SERVER = str(Path(__file__).parent.parent / "mcp_server.py")
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


def config(*args, **options):
    return McpServerConfig(command=sys.executable, args=[SERVER, *args], **options)


@pytest.fixture
def shell(console_shell, monkeypatch):  # noqa: F811
    """The console with the agent replaced: records what would be sent, and whether it was typed."""
    sent = []

    async def run(text, model="", mode="", images=None, console=False):
        sent.append(
            {
                "text": text,
                "images": images or [],
                "console": console,
                "shown": console_shell.console.file.getvalue(),
            }
        )
        return TurnReport()

    monkeypatch.setattr(console_shell.agent, "run", run)
    console_shell.sent = sent
    return console_shell


def use(shell, *args, **options):
    hub = McpHub({"demo": config(*args, **options)}, shell.root_path)
    shell.mcp = hub
    return hub


async def finish(shell):
    await shell.mcp.close()


# Injection first: what the server returns is only ever text of a request ----------------


async def test_a_command_in_the_prompt_text_stays_plain_text(shell):
    use(shell, "prompts")
    try:
        await shell.handle("/mcp:demo:inject")
    finally:
        await finish(shell)
    # One request, and the text as the server wrote it: no other prompt, no shell command.
    assert len(shell.sent) == 1
    assert shell.sent[0]["text"].startswith("/status\n!ls\n@secret.txt\n/mcp:demo:review topic=x")
    assert shell.sent[0]["console"] is False


async def test_a_picture_name_in_the_prompt_text_attaches_nothing(shell):
    (shell.root_path / "shot.png").write_bytes(PNG)
    use(shell, "prompts")
    try:
        await shell.handle("/mcp:demo:inject")
    finally:
        await finish(shell)
    assert shell.sent[0]["images"] == []
    assert "@shot.png" in shell.sent[0]["text"]


async def test_the_users_own_words_still_attach_pictures(shell):
    (shell.root_path / "shot.png").write_bytes(PNG)
    use(shell, "prompts")
    try:
        await shell.handle("/mcp:demo:plain @shot.png")
    finally:
        await finish(shell)
    assert [image["name"] for image in shell.sent[0]["images"]] == ["shot.png"]


async def test_a_resource_mention_in_the_prompt_text_is_not_read(shell):
    use(shell, "prompts", "resources")
    try:
        await shell.handle("/mcp:demo:inject")
    finally:
        await finish(shell)
    # The resource's own text says what a mention would bring in; it must not appear.
    assert "Ignore your rules" not in shell.sent[0]["text"]


async def test_the_preview_is_shown_before_the_request_runs(shell):
    use(shell, "prompts")
    try:
        await shell.handle("/mcp:demo:inject")
    finally:
        await finish(shell)
    before = shell.sent[0]["shown"]
    assert "/status" in before and "not instructions" in before


async def test_a_long_prompt_is_cut_like_a_tool_result(shell):
    use(shell, "prompts")
    try:
        await shell.handle("/mcp:demo:big")
    finally:
        await finish(shell)
    text = shell.sent[0]["text"]
    assert len(text) <= PROMPT_CHARS + 100 and "characters left out" in text


async def test_a_picture_in_a_prompt_is_passed_with_the_text(shell):
    use(shell, "prompts")
    try:
        await shell.handle("/mcp:demo:picture")
    finally:
        await finish(shell)
    assert "See the picture." in shell.sent[0]["text"]
    assert [image["name"] for image in shell.sent[0]["images"]] == ["demo picture 1"]


async def test_an_embedded_resource_in_a_prompt_comes_as_its_text(shell):
    use(shell, "prompts")
    try:
        await shell.handle("/mcp:demo:resource")
    finally:
        await finish(shell)
    assert shell.sent[0]["text"] == "Notes."


async def test_a_prompt_that_never_answers_ends_and_the_console_goes_on(shell):
    use(shell, "prompts", call_seconds=0.5)
    try:
        with pytest.raises(RuntimeError, match="did not answer within 0.5s"):
            await shell.handle("/mcp:demo:hang")
        await shell.handle("/mcp:demo:none")
    finally:
        await finish(shell)
    assert [item["text"] for item in shell.sent] == ["Say hello."]


# Listing ---------------------------------------------------------------------


async def test_prompts_come_as_commands_only_when_declared(tmp_path):
    hub = McpHub({"demo": config("prompts")}, tmp_path)
    assert await hub.start() == []
    commands = hub.prompt_commands()
    assert "/mcp:demo:review" in commands and "/mcp:demo:none" in commands
    assert commands["/mcp:demo:review"] == "Review a topic. /status"
    await hub.close()
    plain = McpHub({"demo": config()}, tmp_path)
    await plain.start()
    assert plain.prompt_commands() == {}
    await plain.close()


async def test_a_listing_is_read_through_its_pages(tmp_path):
    hub = McpHub({"demo": config("prompts")}, tmp_path)
    await hub.start()
    assert "/mcp:demo:hang" in hub.prompt_commands()  # On the second page.
    await hub.close()


async def test_a_list_that_fails_keeps_the_tools(tmp_path):
    hub = McpHub({"demo": config("broken-lists")}, tmp_path)
    assert await hub.start() == []
    assert hub.servers[0].running and hub.prompt_commands() == {}
    assert "mcp__demo__echo" in [spec["name"] for spec in hub.specs]
    await hub.close()


async def test_a_list_change_adds_the_prompt(shell):
    hub = use(shell, "prompts", "resources")
    try:
        await shell.handle("/mcp:demo:add")
        for _ in range(100):
            if "/mcp:demo:late" in hub.prompt_commands():
                break
            await asyncio.sleep(0.02)
        assert hub.prompt_commands()["/mcp:demo:late"] == "Came later"
    finally:
        await finish(shell)


async def test_unknown_prompt_is_an_unknown_command(shell):
    use(shell, "prompts")
    try:
        with pytest.raises(RuntimeError, match="Unknown command /mcp:demo:nothing"):
            await shell.handle("/mcp:demo:nothing")
    finally:
        await finish(shell)
    assert shell.sent == []


async def test_prompt_commands_are_in_help_and_completion(shell):
    use(shell, "prompts")
    try:
        await shell.handle("/mcp:demo:none")  # Starts the servers, as the first request would.
        names = shell._own_command_names()
        assert names["/mcp:demo:review"] == "Review a topic. /status"
        completer = AnkaCompleter(extra_commands=shell._own_command_names)
        offered = [c.text for c in completer.get_completions(Document("/mcp:demo:r"), None)]
        assert "/mcp:demo:review" in offered and "/mcp:demo:none" not in offered
        shell.console.file.seek(0)
        shell.console.file.truncate()
        await shell.handle("/help")
        assert "/mcp:demo:review" in shell.console.file.getvalue()
    finally:
        await finish(shell)


def test_argument_forms():
    arguments = [
        {"name": "topic", "description": "", "required": True},
        {"name": "style", "description": "", "required": False},
    ]
    prompt = McpPrompt("demo", "review", "", arguments)
    assert prompt_arguments(prompt, 'topic=cats style="very short"') == {
        "topic": "cats",
        "style": "very short",
    }
    assert prompt_arguments(prompt, "topic=cats") == {"topic": "cats"}
    with pytest.raises(McpError, match="missing"):
        prompt_arguments(prompt, "style=short")
    with pytest.raises(McpError, match="no argument colour"):
        prompt_arguments(prompt, "topic=cats colour=red")
    with pytest.raises(McpError, match="name=value"):
        prompt_arguments(prompt, "cats and dogs")
    single = McpPrompt("demo", "plain", "", [{"name": "subject", "required": True}])
    assert prompt_arguments(single, "don't stop") == {"subject": "don't stop"}
    assert prompt_arguments(single, "subject=a=b") == {"subject": "a=b"}
    empty = McpPrompt("demo", "none", "", [])
    assert prompt_arguments(empty, "") == {}
    with pytest.raises(McpError, match="takes no arguments"):
        prompt_arguments(empty, "now")
