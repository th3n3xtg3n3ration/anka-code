# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/model auto by difficulty: plain signs decide, the user's yes and both named models are needed."""

from types import SimpleNamespace

import pytest

from anka.agent.difficulty import judge
from anka.cli.config.manager import AnkaCLIConfig
from anka.cli.shell import AnkaInteractiveShell
from tests.scripted import call
from tests.unit.test_agent import make, needs_sandbox, project  # noqa: F401


@pytest.mark.parametrize(
    "text",
    [
        "rename the variable total to amount in cart.py",
        "fix the typo in the README",
        "yazım hatasını düzelt",
        "add a comment to this line",
    ],
)
def test_plain_small_requests_are_easy(text):
    assert judge(text) == "easy"


@pytest.mark.parametrize(
    "text",
    [
        "why does the login fail under load",
        "design a cache for the search results",
        "refactor the payment module and explain the change",
        "change a.py, b.py and c.py to use the new client",
        "x " * 300,
        "neden test geçmiyor, tasarımı gözden geçir",
    ],
)
def test_design_why_many_files_and_long_requests_are_hard(text):
    assert judge(text) == "hard"


def shell_with(settings, roles):
    shell = AnkaInteractiveShell.__new__(AnkaInteractiveShell)
    shell.cfg = AnkaCLIConfig(**settings)
    shell.gateway = SimpleNamespace(role_model=lambda job: roles.get(job, ""))
    return shell


def test_easy_requests_start_on_the_named_easy_model_only_when_the_user_said_yes():
    roles = {"easy": "m-cheap", "stronger": "m-strong"}
    on = shell_with({"agents": {"easy_first": True}}, roles)
    assert on._easy_models("rename the variable") == ("m-cheap", "m-strong")
    assert on._easy_models("why does it fail") is None
    off = shell_with({}, roles)
    assert off._easy_models("rename the variable") is None
    unnamed = shell_with({"agents": {"easy_first": True}}, {"stronger": "m-strong"})
    assert unnamed._easy_models("rename the variable") is None


def test_a_project_cannot_turn_it_on(tmp_path, monkeypatch):
    from anka.cli.config.manager import ConfigManager

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    workspace = tmp_path / "repo"
    workspace.mkdir()
    (workspace / ".anka.yaml").write_text("agents:\n  easy_first: true\n", encoding="utf-8")
    assert ConfigManager(workspace_path=workspace).load_config().agents.easy_first is False


async def test_a_failed_check_moves_the_easy_request_to_the_stronger_model(project):  # noqa: F811
    read = call("read_file", path="shop/a.py")
    edit = call("write_file", path="shop/a.py", content="def a():\n    return 3 - 2\n")
    agent, gateway, _events = make(project, read, edit, "Done.", "Really done.")
    failures = []

    async def check_once(turn, report, repairs):
        failures.append(repairs)  # The first check fails; the next ones pass.
        return "the check says it is wrong" if len(failures) == 1 else None

    agent._verify = check_once
    agent.escalate_to = "m-strong"
    await agent.run("rename a in shop", model="m-cheap", mode="auto")
    models = [request.model_name for request in gateway.requests]
    assert models[0] == "m-cheap"
    assert models[-1] == "m-strong" and "m-cheap" in models
