# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Keys a command prints are hidden from the model, the screen and the saved result.

Who could abuse it: a command that prints a key on purpose (it is masked before anyone sees it),
a file of the project (a file's text is not changed, so an edit still matches what was read), a
broken key store (the patterns still apply), and a key split across two pieces of live output
(the whole is masked again when the next piece lands).
"""

import pytest

from anka.agent import hidden
from anka.agent.events import AgentEvents
from anka.agent.tools import Toolbox, ToolOutcome, TurnContext
from anka.cli import machine
from anka.execution.checkpoint import CheckpointStore
from anka.execution.isolation import CommandResult

KEY = "sk-ant-api03-PRINTEDVALUE987654"
ENV_VALUE = "plainsecretvalue42"


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("ANKA_TEST_SERVICE_TOKEN", ENV_VALUE)
    root = tmp_path / "shop"
    root.mkdir()
    (root / "settings.py").write_text(f"API_KEY = '{KEY}'\n", encoding="utf-8")
    return root


def turn_for(root):
    return TurnContext("auto", CheckpointStore(root, root.parent / "state").begin("t"))


def test_a_known_value_from_the_environment_is_hidden_in_a_command_result(project):
    box = Toolbox(project, AgentEvents())
    outcome = ToolOutcome(f"token is {ENV_VALUE}\n[exit code 0]")
    outcome.command = CommandResult(0, f"token is {ENV_VALUE}", 0.1)
    box._hide_outcome(outcome, True)
    assert ENV_VALUE not in outcome.content and "[hidden]" in outcome.content
    assert ENV_VALUE not in outcome.command.output


def test_a_key_shaped_text_is_hidden_even_when_no_key_is_known(project, monkeypatch):
    monkeypatch.setattr(hidden, "known_values", lambda: [])
    box = Toolbox(project, AgentEvents())
    outcome = ToolOutcome(f"printed {KEY}")
    box._hide_outcome(outcome, True)
    assert KEY not in outcome.content and "[redacted]" in outcome.content


def test_a_broken_key_store_still_hides_key_shaped_text(project, monkeypatch):
    def broken():
        raise RuntimeError("the keyring is locked")

    monkeypatch.setattr(machine, "known_secrets", broken)
    assert hidden.known_values() == []
    assert KEY not in hidden.hide(f"x {KEY}", hidden.known_values())


async def test_a_file_read_keeps_its_text_so_an_edit_still_matches(project):
    box = Toolbox(project, AgentEvents())
    outcome = await box.call(
        {"name": "read_file", "arguments": {"path": "settings.py"}}, turn_for(project)
    )
    assert KEY in outcome.content  # Not hidden: edits copy from what was read.


async def test_a_command_result_is_hidden_when_the_call_returns(project, monkeypatch):
    box = Toolbox(project, AgentEvents())

    async def fake_call(call, turn):
        outcome = ToolOutcome(f"printed {KEY}", failed=False)
        outcome.command = CommandResult(0, f"printed {KEY}", 0.1)
        return outcome

    monkeypatch.setattr(box, "_call", fake_call)
    outcome = await box.call(
        {"name": "run_command", "arguments": {"command": "env"}}, turn_for(project)
    )
    assert KEY not in outcome.content and KEY not in outcome.command.output


async def test_other_tools_output_is_not_changed_by_the_command_rule(project, monkeypatch):
    box = Toolbox(project, AgentEvents())

    async def fake_call(call, turn):
        return ToolOutcome(f"printed {KEY}")

    monkeypatch.setattr(box, "_call", fake_call)
    outcome = await box.call({"name": "fetch_page", "arguments": {}}, turn_for(project))
    assert KEY in outcome.content


def test_live_output_of_a_command_is_masked_on_the_screen(project, monkeypatch):
    from io import StringIO

    from rich.console import Console

    from anka.cli.ui.agent_view import AgentView

    view = AgentView(Console(file=StringIO(), width=80), None)
    view.tool_output(f"part one {ENV_VALUE[:6]}")
    view.tool_output(f"{ENV_VALUE[6:]} and {KEY}")
    assert ENV_VALUE not in view.output and KEY not in view.output
    assert "[hidden]" in view.output and "[redacted]" in view.output


def test_hide_replaces_the_values_it_is_given_and_leaves_the_rest():
    # Which values count is decided where they are read: known_secrets keeps only long ones.
    assert hidden.hide("the value is abc", ["abc"]) == "the value is [hidden]"
    assert hidden.hide("plain words", []) == "plain words"
