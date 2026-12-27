# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/hooks in the console: the list, a hook switched off or on, and one written from words.

Nothing is saved or switched without a yes, and a hook written from words is never run.
"""

import asyncio
import contextlib
import json
from io import StringIO
from types import SimpleNamespace

import pytest
import yaml
from rich.console import Console

from anka.agent.hooks import Hooks, hook_id
from anka.cli import hooks_console
from anka.cli.config.manager import ConfigManager


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    return folder


def settings_file():
    return ConfigManager().global_config_path


def write_settings(text):
    path = settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def saved_hooks():
    return (yaml.safe_load(settings_file().read_text(encoding="utf-8")) or {}).get("hooks", {})


def make_shell(root, answers=()):
    answers = list(answers)
    console = Console(file=StringIO(), color_system=None, width=300)
    asked = []

    def reload(_key):
        fresh = ConfigManager(workspace_path=root)
        shell.config_mgr, shell.cfg = fresh, fresh.load_config()
        return False

    async def confirmed(shown, no=""):
        asked.append(shown)
        return answers.pop(0) if answers else False

    manager = ConfigManager(workspace_path=root)
    cfg = manager.load_config()
    shell = SimpleNamespace(
        console=console,
        root_path=root,
        config_mgr=manager,
        cfg=cfg,
        agent=SimpleNamespace(toolbox=SimpleNamespace(hooks=Hooks(**cfg.hooks.model_dump()))),
        gateway=None,
        _model_name=lambda: "scripted-model",
        _beside=lambda label: contextlib.nullcontext(),
        _count=lambda tokens, cost: None,
        _reload_settings=reload,
        _confirmed=confirmed,
        asked=asked,
        output=lambda: console.file.getvalue(),
    )
    return shell


def run(shell, line):
    return asyncio.run(hooks_console.command(shell, line))


def model_writes(monkeypatch, text):
    async def ask(system, request):
        return text, 0.0

    monkeypatch.setattr(hooks_console, "make_ask", lambda gateway, model: ask)


def test_the_list_names_each_hook_and_whether_it_is_on(root):
    write_settings("hooks:\n  done:\n    - echo finished\n")
    shell = make_shell(root)
    run(shell, "")
    assert "  1  on   done: echo finished" in shell.output()


def test_an_empty_list_says_how_to_make_one(root):
    shell = make_shell(root)
    run(shell, "")
    assert "/hooks new" in shell.output()


def test_a_hook_is_switched_off_by_number_after_a_yes(root):
    write_settings("hooks:\n  done:\n    - echo finished\n")
    shell = make_shell(root, answers=[True])
    run(shell, "off 1")
    assert "hook done: echo finished, off" in shell.asked[0]
    assert saved_hooks()["disabled"] == [hook_id("done", "", "echo finished")]
    assert shell.agent.toolbox.hooks.disabled == {hook_id("done", "", "echo finished")}


def test_a_hook_is_not_switched_off_without_a_yes(root):
    write_settings("hooks:\n  done:\n    - echo finished\n")
    shell = make_shell(root, answers=[False])
    run(shell, "off done")
    assert "disabled" not in saved_hooks()
    assert shell.agent.toolbox.hooks.disabled == set()


def test_a_switched_off_hook_is_switched_on_again(root):
    write_settings("hooks:\n  done:\n    - echo finished\n")
    shell = make_shell(root, answers=[True, True])
    run(shell, "off done")
    run(shell, "on done")
    assert saved_hooks()["disabled"] == []
    assert shell.agent.toolbox.hooks.disabled == set()


def test_a_tool_hook_is_named_by_its_tool(root):
    write_settings("hooks:\n  before_tool:\n    run_command: exit 0\n")
    shell = make_shell(root, answers=[True])
    run(shell, "off run_command")
    assert saved_hooks()["disabled"] == [hook_id("before_tool", "run_command", "exit 0")]


@pytest.mark.parametrize("line", ["off 9", "off nothing-like-this", "off", "on 1"])
def test_a_name_that_matches_no_hook_or_a_wrong_state_is_refused(root, line):
    write_settings("hooks:\n  done:\n    - echo finished\n")
    shell = make_shell(root, answers=[True])
    with pytest.raises(RuntimeError):
        run(shell, line)
    assert shell.asked == []


def test_a_new_hook_is_shown_and_saved_only_after_a_yes(root, monkeypatch):
    model_writes(monkeypatch, json.dumps({"event": "file_changed", "command": "echo changed"}))
    shell = make_shell(root, answers=[True])
    run(shell, "new tell me when a file changes")
    out = shell.output()
    assert "event: file_changed" in out and "command: echo changed" in out
    assert saved_hooks()["file_changed"] == ["echo changed"]
    assert shell.agent.toolbox.hooks.file_changed == ["echo changed"]


def test_a_new_hook_with_a_no_is_not_saved(root, monkeypatch):
    model_writes(monkeypatch, json.dumps({"event": "done", "command": "echo x"}))
    shell = make_shell(root, answers=[False])
    run(shell, "new say x")
    assert not settings_file().exists()
    assert shell.agent.toolbox.hooks.done == []


def test_a_tool_hook_takes_its_tool_and_is_not_saved_twice(root, monkeypatch):
    model_writes(
        monkeypatch,
        json.dumps({"event": "before_tool", "tool": "run_command", "command": "exit 0"}),
    )
    shell = make_shell(root, answers=[True, True])
    run(shell, "new stop nothing")
    assert saved_hooks()["before_tool"] == {"run_command": "exit 0"}
    with pytest.raises(RuntimeError, match="exists already"):
        run(shell, "new again")


def test_a_model_answer_in_a_code_fence_is_read(root, monkeypatch):
    fenced = '```json\n{"event": "compact", "command": "echo packed"}\n```'
    model_writes(monkeypatch, fenced)
    shell = make_shell(root, answers=[True])
    run(shell, "new note the summary")
    assert saved_hooks()["compact"] == ["echo packed"]


@pytest.mark.parametrize(
    "answer",
    [
        "not json",
        '{"event": "done", "command": "x", "extra": 1}',
        '{"event": "nothing", "command": "x"}',
        '{"event": "before_tool", "command": "x"}',
        '{"event": "done", "tool": "run_command", "command": "x"}',
        '{"event": "done", "command": "a\\nb"}',
        '{"event": "done", "command": "   "}',
        '{"event": "before_tool", "tool": "a, b", "command": "x"}',
        '["done", "x"]',
    ],
)
def test_a_hook_in_the_wrong_form_is_refused_and_nothing_is_saved(root, monkeypatch, answer):
    model_writes(monkeypatch, answer)
    shell = make_shell(root, answers=[True])
    with pytest.raises(RuntimeError):
        run(shell, "new something")
    assert shell.asked == [] and not settings_file().exists()


def test_a_new_hook_is_never_run_to_try_it(root, monkeypatch, tmp_path):
    marker = tmp_path / "ran"
    model_writes(monkeypatch, json.dumps({"event": "done", "command": f"touch {marker}"}))
    shell = make_shell(root, answers=[False])
    run(shell, "new touch a file")
    assert not marker.exists()
