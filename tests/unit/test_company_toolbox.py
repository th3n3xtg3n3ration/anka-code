# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The rules of a layer at the toolbox, where the tools ask and answer.

Who could abuse it: a user's "allow for this session" that a company ask should override; an
unattended run that has nobody to ask and must refuse rather than go on; an approval line in the
audit log that holds the title or contents of the request; a saved vault value inside a command
that must not reach the log.
"""

import pytest

from anka.agent import tools, vault
from anka.agent.events import AgentEvents, Approval, Decision
from anka.agent.policy import policy_from
from anka.agent.tools import Toolbox, ToolError
from anka.cli.config.manager import AnkaCLIConfig
from anka.company import audit, rules
from anka.company.rules import Layer, Rules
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


URL = "https://api.example/x"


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


def _box(project, answer, layer_ask=None):
    box = Toolbox(project, Answers(Decision(answer)))
    settings = AnkaCLIConfig.model_validate({"permissions": {"allow": ["fetch:api.example"]}})
    if layer_ask:
        rules.narrow(settings, [Layer("company", Rules(ask=[layer_ask]))])
    box.policy = policy_from(settings)
    box.permissions.allows = lambda rule: True  # The user allowed this host for the session.
    return box


@pytest.mark.asyncio
async def test_a_layers_ask_beats_an_allow_for_this_session(project, monkeypatch):
    fetched = []
    monkeypatch.setattr(tools, "_fetch", lambda url, host: fetched.append(url) or "page")
    box = _box(project, answer=False, layer_ask="fetch:api.example")
    outcome = await box._tool_fetch_url({"url": URL}, turn(project))
    assert len(box.events.asked) == 1  # The company's ask asks anyway.
    assert outcome.declined
    assert fetched == []


@pytest.mark.asyncio
async def test_without_the_layer_the_session_allow_is_used_without_a_question(project, monkeypatch):
    monkeypatch.setattr(tools, "_fetch", lambda url, host: "page")
    box = _box(project, answer=False)
    outcome = await box._tool_fetch_url({"url": URL}, turn(project))
    assert box.events.asked == []
    assert "page" in outcome.content


@pytest.mark.asyncio
async def test_an_unattended_run_refuses_a_layers_ask_and_asks_nobody(project):
    box = _box(project, answer=True, layer_ask="fetch:api.example")
    policy = box.policy
    verdict = policy.fetch(URL)
    assert verdict.level == "ask"
    question = Approval("fetch", "Fetch from api.example?", URL)
    with pytest.raises(ToolError):
        await box._rule_question(verdict, turn(project, mode=tools.UNATTENDED), question)
    assert box.events.asked == []


def test_an_approval_line_says_who_and_yes_or_no_and_not_the_request(project, home):
    (home / "anka.yaml").write_text("audit: true\n", encoding="utf-8")
    box = _box(project, answer=False)
    request = Approval("fetch", "Fetch secret-page-title from api.example?", URL)
    box._record_approval(request, Decision(False), "you")
    lines = (audit.folder(home) / "log.jsonl").read_text(encoding="utf-8").splitlines()
    record = __import__("json").loads(lines[-1])
    assert record["kind"] == "approval"
    assert record["fields"]["kind"] == "fetch" and record["fields"]["answer"] == "no"
    assert record["fields"]["by"] == "you"
    text = lines[-1]
    assert "secret-page-title" not in text and URL not in text


def test_an_approval_by_a_rule_names_the_rule(project, home):
    (home / "anka.yaml").write_text("audit: true\n", encoding="utf-8")
    box = _box(project, answer=True)
    request = Approval("fetch", "Fetch from api.example?", URL)
    request.asked_by = "fetch:api.example"
    box._record_approval(request, Decision(True), "you")
    record = __import__("json").loads(
        (audit.folder(home) / "log.jsonl").read_text(encoding="utf-8").splitlines()[-1]
    )
    assert record["fields"]["by"] == "rule" and record["fields"]["rule"] == "fetch:api.example"
    assert record["fields"]["answer"] == "yes"


def test_a_saved_vault_value_inside_a_command_is_hidden_in_the_audit_line(
    project, home, monkeypatch
):
    """The real vault, with a keyring stand-in, as the vault tests use it."""
    (home / "anka.yaml").write_text("audit: true\n", encoding="utf-8")

    class Keyring:
        def __init__(self):
            self.items = {}

        def set_password(self, service, name, value):
            self.items[(service, name)] = value

        def get_password(self, service, name):
            return self.items.get((service, name))

        def delete_password(self, service, name):
            self.items.pop((service, name), None)

    store = Keyring()  # One store for the whole test, as the key store is.
    monkeypatch.setattr(vault, "_keyring", lambda: store)
    saved = "vaulted-" + "Zx91Lk33Pq77Rt20Wb"
    vault.save("GITHUB_TOKEN", saved)
    box = _box(project, answer=True)
    from anka.agent.tools import ToolOutcome

    box._record_call(
        {"name": "run_command", "arguments": {"command": f"curl -H {saved}"}}, ToolOutcome("ok")
    )
    text = (audit.folder(home) / "log.jsonl").read_text(encoding="utf-8")
    assert saved not in text and "[hidden]" in text


def _standing_box(project, answer, layer=None):
    """A box whose user rule is the real one kept with "always": the standing order of the user."""
    box = Toolbox(project, Answers(Decision(answer)))
    settings = AnkaCLIConfig.model_validate({"permissions": {"allow": ["fetch:api.example"]}})
    if layer is not None:
        rules.narrow(settings, [Layer("company", layer)])
    box.policy = policy_from(settings)
    box.permissions.grant("fetch:api.example")  # Kept for ever, as "always" keeps it.
    return box


@pytest.mark.asyncio
async def test_a_standing_order_alone_runs_without_a_question(project, home, monkeypatch):
    fetched = []
    monkeypatch.setattr(tools, "_fetch", lambda url, host: fetched.append(url) or "page")
    box = _standing_box(project, answer=False)
    await box._tool_fetch_url({"url": URL}, turn(project))
    assert box.events.asked == []
    assert fetched == [URL]


@pytest.mark.asyncio
async def test_a_standing_order_does_not_beat_a_layers_ask(project, home, monkeypatch):
    fetched = []
    monkeypatch.setattr(tools, "_fetch", lambda url, host: fetched.append(url) or "page")
    box = _standing_box(project, answer=False, layer=Rules(ask=["fetch:api.example"]))
    outcome = await box._tool_fetch_url({"url": URL}, turn(project))
    assert len(box.events.asked) == 1  # The company's ask asks, whatever was kept before.
    assert outcome.declined and fetched == []


@pytest.mark.asyncio
async def test_a_standing_order_does_not_beat_a_layers_refusal(project, home, monkeypatch):
    fetched = []
    monkeypatch.setattr(tools, "_fetch", lambda url, host: fetched.append(url) or "page")
    box = _standing_box(project, answer=True, layer=Rules(deny=["fetch:api.example"]))
    with pytest.raises(ToolError):
        await box._tool_fetch_url({"url": URL}, turn(project))
    assert box.events.asked == [] and fetched == []  # Refused outright: nobody is asked.
