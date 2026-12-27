# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The newer ways work starts or leaves the computer pass the rules too: a server or a program
that starts (with "always" kept), a command that logs in, and publishing a page.

Who could abuse it: a kept "always" that would let a company's ask pass unasked; a deny that a
publish button could go around. Each case uses the real toolbox; nothing is started or pushed,
because each one is refused or declined before it runs.
"""

import pytest

from anka.agent import tools
from anka.agent.events import AgentEvents, Decision
from anka.agent.policy import policy_from
from anka.agent.tools import Toolbox, command_rule
from anka.cli.config.manager import AnkaCLIConfig
from anka.company import rules
from anka.company.rules import Layer, Rules
from anka.execution import publish
from anka.execution.checkpoint import CheckpointStore


class Answers(AgentEvents):
    def __init__(self, decision):
        self.decision = decision
        self.asked = []

    async def approve(self, request):
        self.asked.append(request)
        return self.decision


def turn(project, mode="ask"):
    return tools.TurnContext(mode, CheckpointStore(project, project.parent / "state").begin("t"))


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "shop"
    root.mkdir()
    return root


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder = tmp_path / "anka-home"
    folder.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(folder))
    monkeypatch.setattr(rules, "machine_folder", lambda *a, **k: tmp_path / "no-admin")
    return folder


def _box(project, answer, layer=None):
    box = Toolbox(project, Answers(Decision(answer)))
    settings = AnkaCLIConfig.model_validate({})
    if layer is not None:
        rules.narrow(settings, [Layer("company", layer)])
    box.policy = policy_from(settings)
    return box


@pytest.mark.asyncio
async def test_a_server_start_with_always_kept_still_asks_a_layers_ask(project, home):
    command = "python -m http.server 8000"
    box = _box(project, answer=False, layer=Rules(ask=["python -m http.server *"]))
    box.permissions.grant(command_rule(command, "program"))  # Kept with "always".
    outcome = await box._consent_to_start(
        command, turn(project), command_rule(command, "program"), kind="server"
    )
    assert len(box.events.asked) == 1  # The company's ask is asked, whatever was kept.
    assert outcome is not None and outcome.declined


@pytest.mark.asyncio
async def test_a_login_command_with_always_kept_still_asks_a_layers_ask(project, home):
    command = "ssh example.com true"
    box = _box(project, answer=False, layer=Rules(ask=["ssh example.com *"]))
    box.permissions.grant(command_rule(command, "full"))
    outcome = await box._tool_run_command({"command": command, "access": "full"}, turn(project))
    assert len(box.events.asked) == 1
    assert outcome.declined


def test_a_publish_denied_by_a_layer_pushes_nothing_whatever_the_yes(home, monkeypatch):
    layer = Layer("company", Rules(deny=["publish"]))
    monkeypatch.setattr(rules, "reading_for_run", lambda *a, **k: rules.Reading([layer], [], []))
    site = None  # The check comes before the site is read, so no site is needed here.
    pushed = []

    def runner(argv, **kwargs):
        pushed.append(argv)
        raise AssertionError("a push was run")

    with pytest.raises(publish.PublishError, match="does not allow publishing"):
        publish.publish(site, "acme/site", True, "x", runner)
    assert pushed == []
