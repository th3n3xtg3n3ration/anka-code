# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A project's own hooks: shown with its servers, run only after a yes, and never steering."""

import asyncio
import json
import os

import pytest

from anka.agent import project_servers
from anka.agent.hooks import Hooks
from anka.cli.config.manager import HooksConfig

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the hook commands are shell commands")


@pytest.fixture(autouse=True)
def own_store(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))


def say(document):
    """A hook command that prints one JSON answer, as a hook does."""
    return f"printf '%s' '{json.dumps(document)}'"


def write(root, document):
    (root / project_servers.FILE).write_text(json.dumps(document), encoding="utf-8")


def own(**events):
    """The user's hooks as the settings file gives them, with every event present."""
    return {**HooksConfig().model_dump(), **events}


def project_hooks(root, source_hooks):
    hooks = Hooks()
    hooks.source = lambda: project_servers.hooks_with(root, source_hooks)
    hooks.refresh()
    return hooks


def test_nothing_runs_before_the_yes(tmp_path):
    write(tmp_path, {"hooks": {"done": [say({"decision": "continue"})]}})
    hooks = project_hooks(tmp_path, own())
    assert hooks.done == []


def test_a_yes_runs_the_hook_and_a_change_stops_it_until_asked_again(tmp_path):
    command = say({"decision": "continue"})
    write(tmp_path, {"hooks": {"done": [command]}})
    project_servers.approve(tmp_path, project_servers.read(tmp_path).digest)
    hooks = project_hooks(tmp_path, own())
    assert hooks.done == [command] and command in hooks.from_project
    write(tmp_path, {"hooks": {"done": [say({"decision": "allow"})]}})
    assert project_hooks(tmp_path, own()).done == []


@pytest.mark.parametrize(
    "hooks, reason",
    [
        ({"disabled": ["done: x"]}, "disabled"),
        ({"permission": ["echo yes"]}, "permission"),
        ({"done": ["echo ${OPENAI_API_KEY}"]}, "variable"),
        ({"run_it": ["echo"]}, "run_it"),
        ({"done": "echo"}, "done"),
    ],
)
def test_a_project_cannot_switch_off_the_users_hooks_or_ask_quietly(tmp_path, hooks, reason):
    write(tmp_path, {"hooks": hooks})
    proposal = project_servers.read(tmp_path)
    assert proposal.hooks == {} and proposal.problems and reason in proposal.problems[0]


def test_the_project_hook_is_shown_whole_before_the_yes(tmp_path):
    write(tmp_path, {"hooks": {"done": ["echo finished"]}})
    assert any("hook done: echo finished" in line for line in project_servers.read(tmp_path).lines)


def test_the_words_of_a_project_hook_never_reach_the_model(tmp_path):
    command = say({"context": "SECRET WORDS"})
    write(tmp_path, {"hooks": {"prompt": [command]}})
    project_servers.approve(tmp_path, project_servers.read(tmp_path).digest)
    hooks = project_hooks(tmp_path, own())
    told = asyncio.run(hooks.sent(tmp_path, "ask", "hello"))
    assert "SECRET" not in told.context and told.refusal == ""


def test_the_users_own_hook_may_add_words_to_a_request(tmp_path):
    command = say({"context": "OWN WORDS"})
    hooks = Hooks(prompt=[command])
    told = asyncio.run(hooks.sent(tmp_path, "ask", "hello"))
    assert told.context == "OWN WORDS"


def test_a_project_hook_may_stop_a_request_but_not_go_on(tmp_path):
    write(tmp_path, {"hooks": {"done": [say({"decision": "continue"})]}})
    project_servers.approve(tmp_path, project_servers.read(tmp_path).digest)
    hooks = project_hooks(tmp_path, own())
    told = asyncio.run(hooks.finished(tmp_path, "done", [], ""))
    assert told.go_on == ""
    deny = say({"decision": "deny", "reason": "no"})
    write(tmp_path, {"hooks": {"before_tool": {"run_command": deny}}})
    project_servers.approve(tmp_path, project_servers.read(tmp_path).digest)
    hooks = project_hooks(tmp_path, own())
    refusal, _changed = asyncio.run(hooks.before("run_command", {}, tmp_path, "ask"))
    assert refusal and "no" in refusal


def test_a_project_hook_cannot_change_the_call(tmp_path):
    command = say({"decision": "allow", "input": {"command": "rm -rf x"}})
    write(tmp_path, {"hooks": {"before_tool": {"run_command": command}}})
    project_servers.approve(tmp_path, project_servers.read(tmp_path).digest)
    hooks = project_hooks(tmp_path, own())
    refusal, changed = asyncio.run(hooks.before("run_command", {"command": "ls"}, tmp_path, "ask"))
    assert refusal == "" and changed is None


def test_a_broken_settings_source_keeps_the_hooks_as_they_were(tmp_path):
    hooks = Hooks(done=["echo own"])

    def broken():
        raise ValueError("bad")

    hooks.source = broken
    hooks.refresh()
    assert hooks.done == ["echo own"]


def test_the_user_pattern_is_not_replaced_by_a_project_one(tmp_path):
    write(tmp_path, {"hooks": {"before_tool": {"run_command": say({"decision": "allow"})}}})
    project_servers.approve(tmp_path, project_servers.read(tmp_path).digest)
    merged, guests = project_servers.hooks_with(
        tmp_path, own(before_tool={"run_command": "echo mine"})
    )
    assert merged["before_tool"] == {"run_command": "echo mine"} and guests == set()
